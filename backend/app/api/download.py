import asyncio
import contextlib
import json
import os
import re
from collections.abc import Awaitable, Callable, Mapping
from urllib.parse import quote

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from starlette.types import Receive, Scope, Send
from starlette.websockets import WebSocketState

from app.config import Settings
from app.dependencies import (
    ClientIPDep,
    DownloadManagerDep,
    SettingsDep,
    SpotifyServiceDep,
    require_rate_limit,
)
from app.errors import NotFoundError, ServiceUnavailableError, ValidationDomainError
from app.logging import bind_job_id
from app.models import (
    TERMINAL_DOWNLOAD_STATUSES,
    AlbumModel,
    CollectionDownloadRequest,
    DownloadJob,
    DownloadJobType,
    DownloadResponse,
    PlaylistModel,
    TrackDownloadRequest,
    TrackModel,
)
from app.services.download_manager import DownloadManager
from app.services.spotify import validate_spotify_id

router = APIRouter(prefix="/download", tags=["download"])

_download_rate_limit = Depends(require_rate_limit("download"))

_TERMINAL_STATUS_VALUES: frozenset[str] = frozenset(
    status.value for status in TERMINAL_DOWNLOAD_STATUSES
)


def _build_content_disposition(filename: str, fallback: str = "spotidex-download.zip") -> str:
    """Build an RFC 6266 / RFC 5987 Content-Disposition header safe for latin-1 HTTP encoding."""
    stem, dot, ext = filename.rpartition(".")
    raw_stem = stem if dot else filename
    ascii_stem = raw_stem.encode("ascii", "ignore").decode("ascii")
    ascii_stem = re.sub(r'["\\\r\n]+', "", ascii_stem)
    ascii_stem = re.sub(r"\s+", " ", ascii_stem).strip(" ._-")
    ascii_filename = f"{ascii_stem}.{ext}" if ascii_stem and dot else fallback
    encoded_filename = quote(filename)
    return f"attachment; filename=\"{ascii_filename}\"; filename*=UTF-8''{encoded_filename}"


class _TrackedFileResponse(FileResponse):
    """FileResponse that always releases its active-transfer refcount on stream end or error."""

    def __init__(
        self,
        path: str | os.PathLike[str],
        *,
        on_release: Callable[[], None],
        media_type: str | None = None,
        headers: Mapping[str, str] | None = None,
        stat_result: os.stat_result | None = None,
    ) -> None:
        super().__init__(
            path=path,
            media_type=media_type,
            headers=headers,
            stat_result=stat_result,
        )
        self._on_release = on_release

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._on_release()


def _artifact_headers(job_type: DownloadJobType, filename: str) -> dict[str, str]:
    fallback = (
        "spotidex-download.mp3" if job_type == DownloadJobType.TRACK else "spotidex-download.zip"
    )
    return {
        "Content-Disposition": _build_content_disposition(filename, fallback=fallback),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    }


def _build_head_file_response(manager: DownloadManager, job_id: str) -> FileResponse:
    bind_job_id(job_id)
    prepared = manager.inspect_file_serve(job_id)
    return FileResponse(
        path=str(prepared.file_path),
        media_type=prepared.media_type,
        headers=_artifact_headers(prepared.job.type, prepared.filename),
        stat_result=prepared.stat_result,
    )


def _build_get_file_response(manager: DownloadManager, job_id: str) -> FileResponse:
    bind_job_id(job_id)
    prepared, release = manager.acquire_file_serve(job_id)
    try:
        return _TrackedFileResponse(
            path=str(prepared.file_path),
            on_release=release,
            media_type=prepared.media_type,
            headers=_artifact_headers(prepared.job.type, prepared.filename),
            stat_result=prepared.stat_result,
        )
    except Exception:
        release()
        raise


def _is_client_ping(raw_text: str) -> bool:
    stripped = raw_text.strip()
    if stripped.lower() == "ping":
        return True
    try:
        parsed = json.loads(stripped)
    except ValueError:
        return False
    return isinstance(parsed, dict) and parsed.get("type") == "ping"


def _validate_requested_track_ids(
    track_ids: list[str] | None,
    *,
    max_tracks: int,
) -> list[str] | None:
    if track_ids is None:
        return None
    if not track_ids:
        raise ValidationDomainError(
            "Select at least one Track to download",
            code="empty_selection",
        )
    deduped = list(dict.fromkeys(track_ids))
    for track_id in deduped:
        validate_spotify_id(track_id, resource="Track")
    if len(deduped) > max_tracks:
        raise ValidationDomainError(
            f"Selection of {len(deduped)} Tracks exceeds the maximum of "
            f"{max_tracks} Tracks per Download Job",
            code="track_limit_exceeded",
        )
    return deduped


def _select_collection_tracks(
    collection_tracks: list[TrackModel],
    requested_ids: list[str] | None,
    *,
    max_tracks: int,
    resource: str,
) -> list[TrackModel]:
    tracks_by_id: dict[str, TrackModel] = {}
    for track in collection_tracks:
        tracks_by_id.setdefault(track.spotify_id, track)

    if requested_ids is None:
        selected = list(tracks_by_id.values())
        if not selected:
            raise ValidationDomainError(
                f"{resource} has no downloadable Tracks",
                code="empty_selection",
            )
        if len(selected) > max_tracks:
            raise ValidationDomainError(
                f"Selection of {len(selected)} Tracks exceeds the maximum of "
                f"{max_tracks} Tracks per Download Job",
                code="track_limit_exceeded",
            )
        return selected

    unknown_ids = [track_id for track_id in requested_ids if track_id not in tracks_by_id]
    if unknown_ids:
        raise ValidationDomainError(
            f"One or more requested Tracks do not belong to this {resource}",
            code="track_not_in_collection",
        )
    return [tracks_by_id[track_id] for track_id in requested_ids]


@router.post("/track", response_model=DownloadResponse, dependencies=[_download_rate_limit])
async def download_track(
    payload: TrackDownloadRequest,
    spotify: SpotifyServiceDep,
    manager: DownloadManagerDep,
    client_ip: ClientIPDep,
) -> DownloadResponse:
    validated_id = validate_spotify_id(payload.spotify_id, resource="Track")
    manager.check_capacity(client_ip=client_ip)
    track = await spotify.get_track(validated_id)
    job_id = manager.create_job(
        track.name,
        DownloadJobType.TRACK,
        [track],
        client_ip=client_ip,
    )
    bind_job_id(job_id)
    manager.start_download(job_id, [track])
    return DownloadResponse(job_id=job_id)


async def _start_collection_download(
    *,
    payload: CollectionDownloadRequest,
    fetch_collection: Callable[[str], Awaitable[PlaylistModel | AlbumModel]],
    job_type: DownloadJobType,
    resource: str,
    manager: DownloadManager,
    settings: Settings,
    client_ip: str,
) -> DownloadResponse:
    validated_id = validate_spotify_id(payload.spotify_id, resource=resource)
    requested_ids = _validate_requested_track_ids(
        payload.track_ids,
        max_tracks=settings.max_tracks_per_job,
    )
    manager.check_capacity(client_ip=client_ip)
    collection = await fetch_collection(validated_id)
    selected_tracks = _select_collection_tracks(
        collection.tracks,
        requested_ids,
        max_tracks=settings.max_tracks_per_job,
        resource=resource,
    )
    job_id = manager.create_job(
        collection.name,
        job_type,
        selected_tracks,
        client_ip=client_ip,
    )
    bind_job_id(job_id)
    manager.start_download(job_id, selected_tracks)
    return DownloadResponse(job_id=job_id)


@router.post("/playlist", response_model=DownloadResponse, dependencies=[_download_rate_limit])
async def download_playlist(
    payload: CollectionDownloadRequest,
    spotify: SpotifyServiceDep,
    manager: DownloadManagerDep,
    settings: SettingsDep,
    client_ip: ClientIPDep,
) -> DownloadResponse:
    return await _start_collection_download(
        payload=payload,
        fetch_collection=spotify.get_playlist,
        job_type=DownloadJobType.PLAYLIST,
        resource="Playlist",
        manager=manager,
        settings=settings,
        client_ip=client_ip,
    )


@router.post("/album", response_model=DownloadResponse, dependencies=[_download_rate_limit])
async def download_album(
    payload: CollectionDownloadRequest,
    spotify: SpotifyServiceDep,
    manager: DownloadManagerDep,
    settings: SettingsDep,
    client_ip: ClientIPDep,
) -> DownloadResponse:
    return await _start_collection_download(
        payload=payload,
        fetch_collection=spotify.get_album,
        job_type=DownloadJobType.ALBUM,
        resource="Album",
        manager=manager,
        settings=settings,
        client_ip=client_ip,
    )


@router.get("/{job_id}", response_model=DownloadJob)
async def get_download_job(job_id: str, manager: DownloadManagerDep) -> DownloadJob:
    bind_job_id(job_id)
    job = manager.observe_job(job_id)
    if job is None:
        raise NotFoundError("Download Job not found")
    return job


@router.delete("/{job_id}", response_model=DownloadJob)
async def cancel_download_job(job_id: str, manager: DownloadManagerDep) -> DownloadJob:
    bind_job_id(job_id)
    return manager.cancel_job(job_id)


@router.websocket("/{job_id}/status")
async def download_status(
    websocket: WebSocket,
    job_id: str,
    manager: DownloadManagerDep,
    settings: SettingsDep,
) -> None:
    bind_job_id(job_id)
    await websocket.accept()

    if manager.get_ws_snapshot(job_id) is None:
        await websocket.close(code=4004, reason="Download Job not found or expired")
        return

    send_lock = asyncio.Lock()

    async def send_json(payload: dict[str, object]) -> None:
        async with send_lock:
            await websocket.send_json(payload)

    async def close_socket(code: int = 1000, reason: str = "") -> None:
        async with send_lock:
            if websocket.application_state == WebSocketState.CONNECTED:
                await websocket.close(code=code, reason=reason)

    try:
        async with manager.subscribe_job(job_id) as subscription:
            snapshot = manager.get_ws_snapshot(job_id)
            if snapshot is None:
                await close_socket(code=4004, reason="Download Job not found or expired")
                return

            last_sent: dict[str, object] = snapshot.model_dump(mode="json")
            await send_json(last_sent)
            if snapshot.is_terminal:
                await close_socket(code=1000)
                return

            heartbeat_interval = settings.ws_heartbeat_interval_seconds

            async def _stream_updates() -> None:
                nonlocal last_sent
                while True:
                    try:
                        update = await asyncio.wait_for(
                            subscription.get(),
                            timeout=heartbeat_interval,
                        )
                    except TimeoutError:
                        await send_json({"type": "ping"})
                        continue

                    if update is None:
                        await close_socket(code=1000)
                        return
                    if update == last_sent:
                        continue

                    await send_json(update)
                    last_sent = update
                    if update.get("status") in _TERMINAL_STATUS_VALUES:
                        await close_socket(code=1000)
                        return

            async def _receive_client_frames() -> None:
                while True:
                    message = await websocket.receive()
                    if message["type"] == "websocket.disconnect":
                        return
                    raw_text = message.get("text")
                    if isinstance(raw_text, str) and _is_client_ping(raw_text):
                        await send_json({"type": "pong"})

            sender_task = asyncio.create_task(_stream_updates())
            receiver_task = asyncio.create_task(_receive_client_frames())
            done: set[asyncio.Task[None]] = set()
            try:
                done, _pending = await asyncio.wait(
                    {sender_task, receiver_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
            finally:
                for task in (sender_task, receiver_task):
                    if not task.done():
                        task.cancel()
                await asyncio.gather(sender_task, receiver_task, return_exceptions=True)

            for task in done:
                if task.cancelled():
                    continue
                exc = task.exception()
                if exc is not None and not isinstance(exc, (WebSocketDisconnect, RuntimeError)):
                    raise exc
    except ServiceUnavailableError:
        with contextlib.suppress(WebSocketDisconnect, RuntimeError):
            await close_socket(code=1013, reason="Too many active subscribers")
    except WebSocketDisconnect, RuntimeError:
        pass


@router.head("/{job_id}/file", response_model=None)
async def head_download_file(job_id: str, manager: DownloadManagerDep) -> FileResponse:
    return _build_head_file_response(manager, job_id)


@router.get("/{job_id}/file", response_model=None)
async def download_file(job_id: str, manager: DownloadManagerDep) -> FileResponse:
    return _build_get_file_response(manager, job_id)
