import re
from urllib.parse import quote

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

from app.services.download_manager import DownloadManager
from app.models import (
    AlbumModel,
    DownloadJobType,
    DownloadResponse,
    DownloadStatus,
    PlaylistModel,
    TrackModel,
)

router = APIRouter(prefix="/download", tags=["download"])
manager = DownloadManager()


def _build_content_disposition(filename: str, fallback: str = "spotidex-download.zip") -> str:
    """Build an RFC 6266 / RFC 5987 Content-Disposition header safe for latin-1 HTTP encoding."""
    stem, dot, ext = filename.rpartition(".")
    raw_stem = stem if dot else filename
    ascii_stem = raw_stem.encode("ascii", "ignore").decode("ascii")
    ascii_stem = re.sub(r'["\\\r\n]+', "", ascii_stem)
    ascii_stem = re.sub(r"\s+", " ", ascii_stem).strip(" ._-")
    ascii_filename = f"{ascii_stem}.{ext}" if ascii_stem and dot else fallback
    encoded_filename = quote(filename)
    return f'attachment; filename="{ascii_filename}"; filename*=UTF-8\'\'{encoded_filename}'


def _build_file_response(job_id: str) -> FileResponse:
    job, file_path, media_type, filename = manager.prepare_file_serve(job_id)
    fallback = (
        "spotidex-download.mp3"
        if job.type == DownloadJobType.TRACK
        else "spotidex-download.zip"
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


@router.post("/track", response_model=DownloadResponse)
async def download_track(track: TrackModel) -> DownloadResponse:
    job_id = manager.create_job(track.name, DownloadJobType.TRACK, [track])
    manager.start_download(job_id, [track])
    return DownloadResponse(job_id=job_id)


@router.post("/playlist", response_model=DownloadResponse)
async def download_playlist(playlist: PlaylistModel) -> DownloadResponse:
    job_id = manager.create_job(playlist.name, DownloadJobType.PLAYLIST, playlist.tracks)
    manager.start_download(job_id, playlist.tracks)
    return DownloadResponse(job_id=job_id)


@router.post("/album", response_model=DownloadResponse)
async def download_album(album: AlbumModel) -> DownloadResponse:
    job_id = manager.create_job(album.name, DownloadJobType.ALBUM, album.tracks)
    manager.start_download(job_id, album.tracks)
    return DownloadResponse(job_id=job_id)


@router.websocket("/{job_id}/status")
async def download_status(websocket: WebSocket, job_id: str) -> None:
    job = manager.get_job(job_id)
    if job is None:
        await websocket.close(code=4004, reason="Job not found")
        return

    await websocket.accept()

    queue = manager.get_queue(job_id)
    if queue is None:
        await websocket.close(code=4004, reason="Job queue not found")
        return

    try:
        if (
            job.status in (DownloadStatus.COMPLETED, DownloadStatus.FAILED)
            and queue.empty()
        ):
            await websocket.send_json(job.model_dump(mode="json"))
            await websocket.close()
            return

        while True:
            update = await queue.get()
            if update is None:
                break
            await websocket.send_json(update)
        await websocket.close()
    except WebSocketDisconnect:
        pass


@router.head("/{job_id}/file", response_model=None)
async def head_download_file(job_id: str) -> FileResponse:
    return _build_file_response(job_id)


@router.get("/{job_id}/file", response_model=None)
async def download_file(job_id: str) -> FileResponse:
    return _build_file_response(job_id)
