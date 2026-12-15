import asyncio
import contextlib
import os
import re
import shutil
import tempfile
import time
import zipfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.errors import ArtifactExpiredError, NotFoundError
from app.models import TrackModel
from app.services.downloader import build_track_stem

DEFAULT_ARTIFACT_TTL_SECONDS = 300.0
_ARCHIVE_FILENAME = "_archive.zip"
_INJECTED_CLOCK_POLL_INTERVAL_SECONDS = 0.01
_MAX_EXPIRED_HISTORY = 2000


@dataclass(frozen=True, slots=True)
class ArtifactMetadata:
    """Metadata describing a finalized, ready-to-serve ephemeral Artifact."""

    filename: str
    file_size: int
    media_type: str
    expires_at: str


@dataclass(frozen=True, slots=True)
class PreparedArtifact:
    """Resolved on-disk Artifact handle ready for HTTP HEAD/GET serving."""

    file_path: Path
    filename: str
    file_size: int
    media_type: str
    expires_at: str
    stat_result: os.stat_result


class ActiveArtifactTransfer:
    """Refcounted transfer lease for an ephemeral Artifact; release() is idempotent."""

    __slots__ = ("_artifact", "_on_release", "_released")

    def __init__(
        self,
        artifact: PreparedArtifact,
        on_release: Callable[[], None],
    ) -> None:
        self._artifact = artifact
        self._on_release = on_release
        self._released = False

    @property
    def artifact(self) -> PreparedArtifact:
        return self._artifact

    @property
    def file_path(self) -> Path:
        return self._artifact.file_path

    @property
    def filename(self) -> str:
        return self._artifact.filename

    @property
    def file_size(self) -> int:
        return self._artifact.file_size

    @property
    def media_type(self) -> str:
        return self._artifact.media_type

    @property
    def expires_at(self) -> str:
        return self._artifact.expires_at

    @property
    def stat_result(self) -> os.stat_result:
        return self._artifact.stat_result

    def release(self) -> None:
        if not self._released:
            self._released = True
            self._on_release()

    def __enter__(self) -> ActiveArtifactTransfer:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.release()


@dataclass(slots=True)
class _FinalizedArtifact:
    file_path: Path
    filename: str
    file_size: int
    media_type: str
    expires_at: str
    deadline: float


@dataclass(slots=True)
class _WorkspaceEntry:
    job_id: str
    workspace_dir: Path
    artifact: _FinalizedArtifact | None = None
    on_expired: Callable[[str], None] | None = None
    timer_task: asyncio.Task[None] | None = None
    active_transfers: int = 0
    expired: bool = False


def _dir_size_bytes(path: Path) -> int:
    total = 0
    stack: list[Path] = [path]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def _remove_staging_dirs(workspace_dir: Path) -> None:
    for staging_dir in workspace_dir.glob(".track_*"):
        if staging_dir.is_dir():
            shutil.rmtree(staging_dir, ignore_errors=True)


def _build_zip_name(name: str) -> str:
    safe_name = re.sub(r"[^\w\- ]", "", name)
    safe_name = re.sub(r"\s+", " ", safe_name).strip() or "spotidex-download"
    return f"{safe_name}.zip"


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


def _write_zip_archive(
    workspace_dir: Path,
    entries: list[tuple[Path, str]],
) -> tuple[Path, int]:
    zip_path = workspace_dir / _ARCHIVE_FILENAME
    tmp_path = workspace_dir / f"{_ARCHIVE_FILENAME}.tmp"
    try:
        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_STORED) as zf:
            for mp3_path, arcname in entries:
                zf.write(mp3_path, arcname)
        os.replace(tmp_path, zip_path)
    except Exception:
        with contextlib.suppress(OSError):
            tmp_path.unlink()
        raise

    _remove_staging_dirs(workspace_dir)
    return zip_path, zip_path.stat().st_size


class ArtifactStore:
    """Ephemeral per-job Artifact storage, packaging, transfer leases, and TTL expiry (ADR-0001)."""

    def __init__(
        self,
        *,
        temp_dir: Path | None = None,
        artifact_ttl_seconds: float = DEFAULT_ARTIFACT_TTL_SECONDS,
        on_expired: Callable[[str], None] | None = None,
        clock: Callable[[], float] | None = None,
        wall_clock: Callable[[], float] | None = None,
        timer_poll_interval_seconds: float | None = None,
    ) -> None:
        if artifact_ttl_seconds <= 0:
            raise ValueError("artifact_ttl_seconds must be positive")
        if timer_poll_interval_seconds is not None and timer_poll_interval_seconds <= 0:
            raise ValueError("timer_poll_interval_seconds must be positive")

        self._temp_dir = temp_dir
        self._artifact_ttl_seconds = float(artifact_ttl_seconds)
        self._default_on_expired = on_expired
        self._clock: Callable[[], float] = clock if clock is not None else time.monotonic
        self._uses_injected_clock = clock is not None and clock is not time.monotonic
        self._wall_clock = wall_clock
        self._timer_poll_interval_seconds: float | None = (
            float(timer_poll_interval_seconds)
            if timer_poll_interval_seconds is not None
            else (_INJECTED_CLOCK_POLL_INTERVAL_SECONDS if self._uses_injected_clock else None)
        )
        self._anchor_wall = datetime.now(UTC)
        self._anchor_mono = self._clock()

        self._entries: dict[str, _WorkspaceEntry] = {}
        self._expired_ids: dict[str, None] = {}

    @property
    def base_dir(self) -> Path:
        return self._temp_dir if self._temp_dir is not None else Path(tempfile.gettempdir())

    def _compute_expires_at(self, ttl_seconds: float) -> str:
        if self._wall_clock is not None:
            return datetime.fromtimestamp(self._wall_clock() + ttl_seconds, tz=UTC).isoformat()
        if self._uses_injected_clock:
            elapsed = self._clock() - self._anchor_mono
            return (self._anchor_wall + timedelta(seconds=elapsed + ttl_seconds)).isoformat()
        return (datetime.now(UTC) + timedelta(seconds=ttl_seconds)).isoformat()

    def _record_expired_id(self, job_id: str) -> None:
        self._expired_ids[job_id] = None
        while len(self._expired_ids) > _MAX_EXPIRED_HISTORY:
            oldest_key = next(iter(self._expired_ids))
            del self._expired_ids[oldest_key]

    def _cancel_timer(self, entry: _WorkspaceEntry) -> None:
        timer = entry.timer_task
        entry.timer_task = None
        if timer is not None and not timer.done():
            timer.cancel()

    def _complete_expiration(self, job_id: str, entry: _WorkspaceEntry) -> None:
        if self._entries.get(job_id) is not entry:
            return
        self._cancel_timer(entry)
        self._entries.pop(job_id, None)
        self._record_expired_id(job_id)
        shutil.rmtree(entry.workspace_dir, ignore_errors=True)
        if entry.on_expired is not None:
            entry.on_expired(job_id)

    def _expire_entry_now(self, entry: _WorkspaceEntry) -> None:
        if self._entries.get(entry.job_id) is not entry:
            return
        self._cancel_timer(entry)
        if entry.active_transfers > 0:
            entry.expired = True
            return
        self._complete_expiration(entry.job_id, entry)

    def _expire_if_due(self, job_id: str) -> bool:
        entry = self._entries.get(job_id)
        if entry is None or entry.expired or entry.artifact is None:
            return False
        if self._clock() >= entry.artifact.deadline:
            self._expire_entry_now(entry)
            return True
        return False

    def expire_due(self) -> list[str]:
        """Synchronously expire all finalized Artifacts whose monotonic deadline has elapsed."""
        now = self._clock()
        expired_now: list[str] = []
        for job_id, entry in list(self._entries.items()):
            if entry.expired or entry.artifact is None:
                continue
            if now >= entry.artifact.deadline:
                self._expire_entry_now(entry)
                expired_now.append(job_id)
        return expired_now

    def _ensure_timer_armed(self, entry: _WorkspaceEntry) -> None:
        if entry.timer_task is not None and not entry.timer_task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        entry.timer_task = loop.create_task(self._run_expiration_timer(entry))

    async def _run_expiration_timer(self, entry: _WorkspaceEntry) -> None:
        current_task = asyncio.current_task()
        try:
            while True:
                if self._entries.get(entry.job_id) is not entry or entry.expired:
                    return
                artifact = entry.artifact
                if artifact is None:
                    return
                remaining = artifact.deadline - self._clock()
                if remaining <= 0:
                    break
                sleep_for = (
                    min(remaining, self._timer_poll_interval_seconds)
                    if self._timer_poll_interval_seconds is not None
                    else remaining
                )
                await asyncio.sleep(sleep_for)

            if self._entries.get(entry.job_id) is not entry or entry.timer_task is not current_task:
                return
            entry.timer_task = None
            self._expire_entry_now(entry)
        except asyncio.CancelledError:
            pass

    def _arm_artifact(
        self,
        entry: _WorkspaceEntry,
        *,
        file_path: Path,
        filename: str,
        file_size: int,
        media_type: str,
        on_expired: Callable[[str], None] | None,
    ) -> ArtifactMetadata:
        callback = on_expired if on_expired is not None else self._default_on_expired
        expires_at = self._compute_expires_at(self._artifact_ttl_seconds)
        deadline = self._clock() + self._artifact_ttl_seconds
        entry.on_expired = callback
        entry.expired = False
        entry.artifact = _FinalizedArtifact(
            file_path=file_path,
            filename=filename,
            file_size=file_size,
            media_type=media_type,
            expires_at=expires_at,
            deadline=deadline,
        )
        self._ensure_timer_armed(entry)
        return ArtifactMetadata(
            filename=filename,
            file_size=file_size,
            media_type=media_type,
            expires_at=expires_at,
        )

    def sweep_orphans(self, *, max_age_seconds: float | None = None) -> int:
        base = self.base_dir
        if not base.is_dir():
            return 0
        active_dirs = {entry.workspace_dir.resolve() for entry in self._entries.values()}
        removed = 0
        now = self._wall_clock() if self._wall_clock is not None else time.time()
        for entry in base.glob("spotidex_*"):
            if not entry.is_dir() or entry.name.startswith("spotidex_test_"):
                continue
            if entry.resolve() in active_dirs:
                continue
            if max_age_seconds is not None:
                try:
                    mtime = entry.stat().st_mtime
                except OSError:
                    continue
                if (now - mtime) <= max_age_seconds:
                    continue
            shutil.rmtree(entry, ignore_errors=True)
            removed += 1
        return removed

    def open_workspace(self, job_id: str) -> Path:
        if job_id in self._entries:
            raise ValueError(f"Workspace is already open for Download Job {job_id}")
        base = self.base_dir
        base.mkdir(parents=True, exist_ok=True)
        workspace_dir = Path(tempfile.mkdtemp(prefix="spotidex_", dir=str(base)))
        self._expired_ids.pop(job_id, None)
        self._entries[job_id] = _WorkspaceEntry(job_id=job_id, workspace_dir=workspace_dir)
        return workspace_dir

    def open_track_staging_dir(self, job_id: str, index: int) -> Path:
        entry = self._entries.get(job_id)
        if entry is None or entry.expired:
            raise NotFoundError("Download Job workspace not found")
        stage_dir = entry.workspace_dir / f".track_{index:04d}"
        shutil.rmtree(stage_dir, ignore_errors=True)
        stage_dir.mkdir(parents=True, exist_ok=True)
        return stage_dir

    def finalize_track(
        self,
        job_id: str,
        track: TrackModel,
        mp3_path: Path,
        *,
        on_expired: Callable[[str], None] | None = None,
    ) -> ArtifactMetadata:
        entry = self._entries.get(job_id)
        if entry is None or entry.expired:
            raise FileNotFoundError("Download Job workspace not found")
        if not mp3_path.is_file():
            raise FileNotFoundError("Downloaded MP3 file not found")

        filename = f"{build_track_stem(track)}.mp3"
        if (
            mp3_path.parent.name.startswith(".track_")
            and mp3_path.parent.parent.resolve() == entry.workspace_dir.resolve()
        ):
            final_path = entry.workspace_dir / filename
            os.replace(mp3_path, final_path)
            _remove_staging_dirs(entry.workspace_dir)
        else:
            final_path = mp3_path

        file_size = final_path.stat().st_size
        return self._arm_artifact(
            entry,
            file_path=final_path,
            filename=filename,
            file_size=file_size,
            media_type="audio/mpeg",
            on_expired=on_expired,
        )

    async def finalize_collection(
        self,
        job_id: str,
        collection_name: str,
        tracks: Sequence[TrackModel],
        track_paths: Mapping[int, Path],
        *,
        on_expired: Callable[[str], None] | None = None,
    ) -> ArtifactMetadata:
        entry = self._entries.get(job_id)
        if entry is None or entry.expired:
            raise FileNotFoundError("Download Job workspace not found")

        entries: list[tuple[Path, str]] = []
        used_names: set[str] = set()
        for idx, track in enumerate(tracks):
            mp3_path = track_paths.get(idx)
            if mp3_path is None or not mp3_path.is_file():
                continue
            arcname = _resolve_unique_zip_filename(build_track_stem(track), used_names)
            entries.append((mp3_path, arcname))

        if not entries:
            raise FileNotFoundError("No MP3 files available to package")

        zip_name = _build_zip_name(collection_name)
        try:
            zip_path, file_size = await asyncio.to_thread(
                _write_zip_archive,
                entry.workspace_dir,
                entries,
            )
        except BaseException:
            if self._entries.get(job_id) is not entry:
                shutil.rmtree(entry.workspace_dir, ignore_errors=True)
            raise

        if self._entries.get(job_id) is not entry or entry.expired:
            shutil.rmtree(entry.workspace_dir, ignore_errors=True)
            raise FileNotFoundError("Download Job workspace was discarded during packaging")

        return self._arm_artifact(
            entry,
            file_path=zip_path,
            filename=zip_name,
            file_size=file_size,
            media_type="application/zip",
            on_expired=on_expired,
        )

    def _resolve_live_entry(self, job_id: str) -> tuple[_WorkspaceEntry, _FinalizedArtifact]:
        self._expire_if_due(job_id)
        entry = self._entries.get(job_id)
        if entry is None:
            if job_id in self._expired_ids:
                raise ArtifactExpiredError("Artifact expired")
            raise NotFoundError("Artifact not found")
        if entry.expired:
            raise ArtifactExpiredError("Artifact expired")
        if entry.artifact is None:
            raise NotFoundError("Artifact not found")
        return entry, entry.artifact

    def inspect(self, job_id: str) -> PreparedArtifact:
        """Strictly read-only Artifact lookup for HEAD checks (never mutates TTL or refcount)."""
        entry, artifact = self._resolve_live_entry(job_id)
        try:
            stat_result = os.stat(artifact.file_path)
        except OSError as exc:
            self._expire_entry_now(entry)
            raise ArtifactExpiredError("Artifact expired") from exc

        return PreparedArtifact(
            file_path=artifact.file_path,
            filename=artifact.filename,
            file_size=stat_result.st_size,
            media_type=artifact.media_type,
            expires_at=artifact.expires_at,
            stat_result=stat_result,
        )

    def acquire_transfer(
        self,
        job_id: str,
        *,
        on_expired: Callable[[str], None] | None = None,
    ) -> ActiveArtifactTransfer:
        """Acquire a refcounted transfer lease and refresh the Artifact TTL for GET streams."""
        entry, artifact = self._resolve_live_entry(job_id)
        try:
            stat_result = os.stat(artifact.file_path)
        except OSError as exc:
            self._expire_entry_now(entry)
            raise ArtifactExpiredError("Artifact expired") from exc

        if on_expired is not None:
            entry.on_expired = on_expired
        refreshed_expires_at = self._compute_expires_at(self._artifact_ttl_seconds)
        refreshed_deadline = self._clock() + self._artifact_ttl_seconds
        entry.artifact = _FinalizedArtifact(
            file_path=artifact.file_path,
            filename=artifact.filename,
            file_size=stat_result.st_size,
            media_type=artifact.media_type,
            expires_at=refreshed_expires_at,
            deadline=refreshed_deadline,
        )
        entry.active_transfers += 1
        self._ensure_timer_armed(entry)

        prepared = PreparedArtifact(
            file_path=artifact.file_path,
            filename=artifact.filename,
            file_size=stat_result.st_size,
            media_type=artifact.media_type,
            expires_at=refreshed_expires_at,
            stat_result=stat_result,
        )
        return ActiveArtifactTransfer(
            prepared,
            on_release=lambda: self._release_transfer(job_id, entry),
        )

    def _release_transfer(self, job_id: str, entry: _WorkspaceEntry) -> None:
        entry.active_transfers = max(0, entry.active_transfers - 1)
        if entry.active_transfers > 0:
            return
        if self._entries.get(job_id) is not entry:
            return
        if entry.expired or (
            entry.artifact is not None and self._clock() >= entry.artifact.deadline
        ):
            self._complete_expiration(job_id, entry)

    def is_expired(self, job_id: str) -> bool:
        self._expire_if_due(job_id)
        entry = self._entries.get(job_id)
        return entry is None or entry.expired

    def active_transfer_count(self, job_id: str) -> int:
        entry = self._entries.get(job_id)
        return entry.active_transfers if entry is not None else 0

    def active_timer_tasks(self) -> set[asyncio.Task[None]]:
        return {
            entry.timer_task
            for entry in self._entries.values()
            if entry.timer_task is not None and not entry.timer_task.done()
        }

    def discard(self, job_id: str) -> None:
        entry = self._entries.pop(job_id, None)
        if entry is None:
            return
        self._cancel_timer(entry)
        shutil.rmtree(entry.workspace_dir, ignore_errors=True)

    def total_used_bytes(self) -> int:
        self.expire_due()
        total = 0
        for entry in tuple(self._entries.values()):
            total += _dir_size_bytes(entry.workspace_dir)
        return total

    async def shutdown(self) -> None:
        entries = list(self._entries.values())
        self._entries.clear()
        self._expired_ids.clear()

        timers: list[asyncio.Task[None]] = []
        for entry in entries:
            timer = entry.timer_task
            entry.timer_task = None
            if timer is not None:
                timer.cancel()
                timers.append(timer)
        if timers:
            await asyncio.gather(*timers, return_exceptions=True)

        for entry in entries:
            shutil.rmtree(entry.workspace_dir, ignore_errors=True)
