import asyncio
import contextlib
import json
import re
from urllib.parse import quote

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from starlette.websockets import WebSocketState

from app.dependencies import DownloadManagerDep, SettingsDep
from app.errors import NotFoundError, ServiceUnavailableError
from app.logging import bind_job_id
from app.models import (
    TERMINAL_DOWNLOAD_STATUSES,
    AlbumModel,
    DownloadJob,
    DownloadJobType,
    DownloadResponse,
    PlaylistModel,
    TrackModel,
)
from app.services.download_manager import DownloadManager

router = APIRouter(prefix="/download", tags=["download"])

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


def _build_file_response(manager: DownloadManager, job_id: str) -> FileResponse:
    bind_job_id(job_id)
    job, file_path, media_type, filename = manager.prepare_file_serve(job_id)
    fallback = (
        "spotidex-download.mp3" if job.type == DownloadJobType.TRACK else "spotidex-download.zip"
    )
    return FileResponse(
        path=str(file_path),
        media_type=media_type,
        headers={
            "Content-Disposition": _build_content_disposition(filename, fallback=fallback),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


def _is_client_ping(raw_text: str) -> bool:
    stripped = raw_text.strip()
    if stripped.lower() == "ping":
        return True
    try:
        parsed = json.loads(stripped)
    except ValueError:
        return False
    return isinstance(parsed, dict) and parsed.get("type") == "ping"


@router.post("/track", response_model=DownloadResponse)
async def download_track(track: TrackModel, manager: DownloadManagerDep) -> DownloadResponse:
    job_id = manager.create_job(track.name, DownloadJobType.TRACK, [track])
    bind_job_id(job_id)
    manager.start_download(job_id, [track])
    return DownloadResponse(job_id=job_id)


@router.post("/playlist", response_model=DownloadResponse)
async def download_playlist(
    playlist: PlaylistModel,
    manager: DownloadManagerDep,
) -> DownloadResponse:
    job_id = manager.create_job(playlist.name, DownloadJobType.PLAYLIST, playlist.tracks)
    bind_job_id(job_id)
    manager.start_download(job_id, playlist.tracks)
    return DownloadResponse(job_id=job_id)


@router.post("/album", response_model=DownloadResponse)
async def download_album(album: AlbumModel, manager: DownloadManagerDep) -> DownloadResponse:
    job_id = manager.create_job(album.name, DownloadJobType.ALBUM, album.tracks)
    bind_job_id(job_id)
    manager.start_download(job_id, album.tracks)
    return DownloadResponse(job_id=job_id)


@router.get("/{job_id}", response_model=DownloadJob)
async def get_download_job(job_id: str, manager: DownloadManagerDep) -> DownloadJob:
    bind_job_id(job_id)
    job = manager.get_job(job_id)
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

    if manager.get_job(job_id) is None:
        await websocket.close(code=4004, reason="Download Job not found")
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
            snapshot = manager.get_job(job_id)
            if snapshot is None:
                await close_socket(code=4004, reason="Download Job not found")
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
    return _build_file_response(manager, job_id)


@router.get("/{job_id}/file", response_model=None)
async def download_file(job_id: str, manager: DownloadManagerDep) -> FileResponse:
    return _build_file_response(manager, job_id)
