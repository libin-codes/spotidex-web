import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol, runtime_checkable
from uuid import uuid4

from app.errors import ServiceUnavailableError
from app.models import (
    TERMINAL_DOWNLOAD_STATUSES,
    DownloadJob,
    DownloadJobType,
    DownloadStatus,
    TrackDownloadProgress,
    TrackDownloadStatus,
    TrackModel,
)

DEFAULT_MAX_JOBS = 100
DEFAULT_MAX_TOMBSTONES = 500


@dataclass(frozen=True, slots=True)
class JobTombstone:
    """Compact post-expiry metadata retained briefly so expired Artifacts return 410 Gone."""

    job_id: str
    name: str
    type: DownloadJobType
    status: DownloadStatus
    total: int
    completed: int
    failed: int
    created_at: str
    overall_progress: float
    filename: str | None
    file_size: int | None
    expires_at: str | None
    evict_at: float
    tracks: tuple[TrackDownloadProgress, ...] = ()

    @classmethod
    def from_job(cls, job: DownloadJob, *, evict_at: float) -> JobTombstone:
        preserved_tracks = (
            tuple(t.model_copy(deep=True) for t in job.tracks)
            if job.status == DownloadStatus.FAILED
            else ()
        )
        return cls(
            job_id=job.job_id,
            name=job.name,
            type=job.type,
            status=job.status,
            total=job.total,
            completed=job.completed,
            failed=job.failed,
            created_at=job.created_at,
            overall_progress=job.overall_progress,
            filename=job.filename,
            file_size=job.file_size,
            expires_at=job.expires_at,
            evict_at=evict_at,
            tracks=preserved_tracks,
        )

    def to_download_job(self) -> DownloadJob:
        return DownloadJob(
            job_id=self.job_id,
            name=self.name,
            type=self.type,
            status=self.status,
            total=self.total,
            completed=self.completed,
            failed=self.failed,
            tracks=[t.model_copy(deep=True) for t in self.tracks],
            created_at=self.created_at,
            overall_progress=self.overall_progress,
            filename=self.filename,
            file_size=self.file_size,
            expires_at=self.expires_at,
        )


@runtime_checkable
class JobRepository(Protocol):
    def create(
        self,
        name: str,
        job_type: DownloadJobType,
        tracks: list[TrackModel],
    ) -> DownloadJob: ...

    def get(self, job_id: str) -> DownloadJob | None: ...

    def is_tombstoned(self, job_id: str) -> bool: ...

    def update_track_progress(
        self,
        job_id: str,
        index: int,
        status: TrackDownloadStatus,
        percent: float,
        error: str | None = None,
    ) -> DownloadJob | None: ...

    def mark_track_completed(self, job_id: str, index: int) -> DownloadJob | None: ...

    def mark_track_failed(
        self,
        job_id: str,
        index: int,
        error: str | None = None,
    ) -> DownloadJob | None: ...

    def set_file_info(
        self,
        job_id: str,
        filename: str,
        file_size: int,
        expires_at: str | None = None,
    ) -> DownloadJob | None: ...

    def set_expires_at(self, job_id: str, expires_at: str) -> DownloadJob | None: ...

    def set_status(self, job_id: str, status: DownloadStatus) -> DownloadJob | None: ...

    def tombstone(self, job_id: str, ttl_seconds: float) -> bool: ...

    def evict(self, job_id: str) -> bool: ...

    def evict_expired(self) -> list[str]: ...

    def active_job_count(self) -> int: ...

    def stored_job_count(self) -> int: ...


def _calculate_overall(job: DownloadJob) -> float:
    if job.status == DownloadStatus.COMPLETED:
        return 100.0
    if job.status == DownloadStatus.PACKAGING:
        return 97.0
    if job.status in (DownloadStatus.CANCELLED, DownloadStatus.FAILED):
        return job.overall_progress
    if job.total <= 0:
        return 0.0

    finished_progress = sum(
        100.0
        for t in job.tracks
        if t.status in (TrackDownloadStatus.COMPLETED, TrackDownloadStatus.FAILED)
    )
    downloading_progress = sum(
        max(0.0, min(100.0, t.percent))
        for t in job.tracks
        if t.status == TrackDownloadStatus.DOWNLOADING
    )
    raw = (finished_progress + downloading_progress) / job.total
    computed = min(99.0, raw) if job.type == DownloadJobType.TRACK else min(95.0, raw * 0.95)
    return max(job.overall_progress, computed)


class InMemoryJobRepository:
    """Bounded in-process Download Job state store with tombstone eviction (ADR-0002)."""

    def __init__(
        self,
        *,
        max_jobs: int = DEFAULT_MAX_JOBS,
        max_tombstones: int = DEFAULT_MAX_TOMBSTONES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_jobs < 1:
            raise ValueError("max_jobs must be at least 1")
        if max_tombstones < 1:
            raise ValueError("max_tombstones must be at least 1")
        self._max_jobs = max_jobs
        self._max_tombstones = max_tombstones
        self._clock = clock
        self._jobs: dict[str, DownloadJob] = {}
        self._tombstones: dict[str, JobTombstone] = {}

    def create(
        self,
        name: str,
        job_type: DownloadJobType,
        tracks: list[TrackModel],
    ) -> DownloadJob:
        self.evict_expired()
        if len(self._jobs) >= self._max_jobs:
            self._evict_oldest_terminal_live_job()
        if len(self._jobs) >= self._max_jobs:
            raise ServiceUnavailableError(
                "Server has reached Download Job storage capacity",
                retry_after=5,
            )

        job_id = str(uuid4())
        job = DownloadJob(
            job_id=job_id,
            name=name,
            type=job_type,
            total=len(tracks),
            tracks=[
                TrackDownloadProgress(
                    spotify_id=t.spotify_id,
                    name=t.name,
                    artists=list(t.artists),
                    duration_seconds=t.duration_seconds,
                )
                for t in tracks
            ],
            created_at=datetime.now(UTC).isoformat(),
        )
        self._jobs[job_id] = job
        return job.model_copy(deep=True)

    def get(self, job_id: str) -> DownloadJob | None:
        live_job = self._jobs.get(job_id)
        if live_job is not None:
            return live_job.model_copy(deep=True)

        tombstone = self._tombstones.get(job_id)
        if tombstone is None:
            return None
        if self._clock() >= tombstone.evict_at:
            del self._tombstones[job_id]
            return None
        return tombstone.to_download_job()

    def is_tombstoned(self, job_id: str) -> bool:
        tombstone = self._tombstones.get(job_id)
        if tombstone is None:
            return False
        if self._clock() >= tombstone.evict_at:
            del self._tombstones[job_id]
            return False
        return True

    def update_track_progress(
        self,
        job_id: str,
        index: int,
        status: TrackDownloadStatus,
        percent: float,
        error: str | None = None,
    ) -> DownloadJob | None:
        job = self._jobs.get(job_id)
        if job is None or job.is_terminal:
            return None
        progress = job.tracks[index]
        progress.status = status
        progress.percent = percent
        progress.error = error
        job.overall_progress = _calculate_overall(job)
        return job.model_copy(deep=True)

    def mark_track_completed(self, job_id: str, index: int) -> DownloadJob | None:
        job = self._jobs.get(job_id)
        if job is None or job.is_terminal:
            return None
        progress = job.tracks[index]
        progress.status = TrackDownloadStatus.COMPLETED
        progress.percent = 100.0
        progress.error = None
        job.completed += 1
        job.overall_progress = _calculate_overall(job)
        return job.model_copy(deep=True)

    def mark_track_failed(
        self,
        job_id: str,
        index: int,
        error: str | None = None,
    ) -> DownloadJob | None:
        job = self._jobs.get(job_id)
        if job is None or job.is_terminal:
            return None
        progress = job.tracks[index]
        progress.status = TrackDownloadStatus.FAILED
        progress.percent = 0.0
        if error is not None:
            progress.error = error
        job.failed += 1
        job.overall_progress = _calculate_overall(job)
        return job.model_copy(deep=True)

    def set_file_info(
        self,
        job_id: str,
        filename: str,
        file_size: int,
        expires_at: str | None = None,
    ) -> DownloadJob | None:
        job = self._jobs.get(job_id)
        if job is None or job.is_terminal:
            return None
        job.filename = filename
        job.file_size = file_size
        if expires_at is not None:
            job.expires_at = expires_at
        return job.model_copy(deep=True)

    def set_expires_at(self, job_id: str, expires_at: str) -> DownloadJob | None:
        job = self._jobs.get(job_id)
        if job is None:
            return None
        job.expires_at = expires_at
        return job.model_copy(deep=True)

    def set_status(self, job_id: str, status: DownloadStatus) -> DownloadJob | None:
        job = self._jobs.get(job_id)
        if job is None or job.is_terminal:
            return None
        job.status = status
        job.overall_progress = _calculate_overall(job)
        return job.model_copy(deep=True)

    def tombstone(self, job_id: str, ttl_seconds: float) -> bool:
        job = self._jobs.pop(job_id, None)
        if job is None:
            return False
        if ttl_seconds <= 0:
            self._tombstones.pop(job_id, None)
            return True

        self.evict_expired()
        while len(self._tombstones) >= self._max_tombstones:
            oldest_key = next(iter(self._tombstones))
            del self._tombstones[oldest_key]

        self._tombstones[job_id] = JobTombstone.from_job(
            job,
            evict_at=self._clock() + ttl_seconds,
        )
        return True

    def evict(self, job_id: str) -> bool:
        removed_live = self._jobs.pop(job_id, None) is not None
        removed_tombstone = self._tombstones.pop(job_id, None) is not None
        return removed_live or removed_tombstone

    def evict_expired(self) -> list[str]:
        now = self._clock()
        expired_ids = [
            job_id for job_id, tombstone in self._tombstones.items() if now >= tombstone.evict_at
        ]
        for job_id in expired_ids:
            del self._tombstones[job_id]
        return expired_ids

    def active_job_count(self) -> int:
        return sum(1 for job in self._jobs.values() if job.status not in TERMINAL_DOWNLOAD_STATUSES)

    def stored_job_count(self) -> int:
        self.evict_expired()
        return len(self._jobs) + len(self._tombstones)

    def _evict_oldest_terminal_live_job(self) -> None:
        for job_id, job in list(self._jobs.items()):
            if job.is_terminal:
                del self._jobs[job_id]
                return
