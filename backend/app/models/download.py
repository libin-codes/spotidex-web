from enum import StrEnum

from pydantic import BaseModel


class TrackDownloadStatus(StrEnum):
    PENDING = "pending"
    DOWNLOADING = "downloading"
    COMPLETED = "completed"
    FAILED = "failed"


class TrackDownloadProgress(BaseModel):
    spotify_id: str
    name: str
    artists: list[str]
    status: TrackDownloadStatus = TrackDownloadStatus.PENDING
    percent: float = 0.0
    error: str | None = None
    duration_seconds: int = 0


class DownloadJobType(StrEnum):
    TRACK = "track"
    PLAYLIST = "playlist"
    ALBUM = "album"


class DownloadStatus(StrEnum):
    PENDING = "pending"
    DOWNLOADING = "downloading"
    PACKAGING = "packaging"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_DOWNLOAD_STATUSES: frozenset[DownloadStatus] = frozenset(
    {
        DownloadStatus.COMPLETED,
        DownloadStatus.FAILED,
        DownloadStatus.CANCELLED,
    }
)


class DownloadJob(BaseModel):
    job_id: str
    name: str
    type: DownloadJobType
    status: DownloadStatus = DownloadStatus.PENDING
    total: int
    completed: int = 0
    failed: int = 0
    tracks: list[TrackDownloadProgress]
    created_at: str
    overall_progress: float = 0.0
    filename: str | None = None
    file_size: int | None = None
    expires_at: str | None = None

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_DOWNLOAD_STATUSES


class DownloadResponse(BaseModel):
    job_id: str
