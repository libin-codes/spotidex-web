import asyncio
import threading
import zipfile
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import Settings
from app.main import create_app
from app.models import DownloadStatus, PlaylistModel, TrackModel
from app.services.downloader import _sanitize_filename_part
from tests.conftest import make_mock_spotify_transport

TRACK_ID_1 = "1111111111111111111111"
TRACK_ID_2 = "2222222222222222222222"
TRACK_ID_WS = "3333333333333333333333"
PLAYLIST_ID_1 = "7DgPQwzEoUVfQYBiMLER9Z"


def _offline_settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        client_id="test-client-id",
        client_secret="test-client-secret",
        temp_dir=tmp_path / "tmp",
        cache_db_path=tmp_path / "cache" / "cache.sqlite3",
    )


def _sample_track(
    spotify_id: str = TRACK_ID_1,
    name: str = "Café / Night",
    artist: str = "Artist One",
) -> TrackModel:
    return TrackModel(
        spotify_id=spotify_id,
        name=name,
        cover_url="",
        artists=[artist],
        album_name="Test Album",
        year="2026",
        duration_seconds=180,
    )


def _fake_download_track(
    track: TrackModel,
    output_dir: str,
    on_progress: Callable[[float], None],
) -> None:
    for pct in (10.0, 10.2, 50.0, 97.0):
        on_progress(pct)
    safe_name = _sanitize_filename_part(track.name) or "track"
    safe_artist = _sanitize_filename_part(track.artists[0]) if track.artists else ""
    stem = f"{safe_name} - {safe_artist}" if safe_artist else safe_name
    mp3_path = Path(output_dir) / f"{stem}.mp3"
    mp3_path.write_bytes(b"ID3" + b"\x00" * 4096)


@pytest.mark.asyncio
async def test_single_track_pipeline_and_repeatable_file_serve(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.services.download_manager.download_track", _fake_download_track)

    track = _sample_track()
    app = create_app(
        settings=_offline_settings(tmp_path),
        spotify_transport=make_mock_spotify_transport(tracks=[track]),
    )
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            post_res = await client.post("/download/track", json={"spotify_id": track.spotify_id})
            assert post_res.status_code == 200
            job_id = post_res.json()["job_id"]

            manager = app.state.download_manager
            for _ in range(50):
                job = manager.get_job(job_id)
                if job and job.status == DownloadStatus.COMPLETED:
                    break
                await asyncio.sleep(0.05)

            job = manager.get_job(job_id)
            assert job is not None
            assert job.status == DownloadStatus.COMPLETED
            assert job.overall_progress == 100.0
            assert job.completed == 1
            assert job.filename == "Café Night - Artist One.mp3"
            assert job.file_size == 4099
            assert job.expires_at is not None

            # HEAD check succeeds without removing file
            head_res = await client.head(f"/download/{job_id}/file")
            assert head_res.status_code == 200
            assert head_res.headers["content-type"] == "audio/mpeg"
            assert head_res.headers["x-content-type-options"] == "nosniff"
            assert "attachment;" in head_res.headers["content-disposition"]
            assert "filename*=UTF-8''" in head_res.headers["content-disposition"]

            # First GET serves full MP3
            first_get = await client.get(f"/download/{job_id}/file")
            assert first_get.status_code == 200
            assert len(first_get.content) == 4099

            # Second GET (e.g., user tapping Save MP3 again on mobile) still succeeds
            second_get = await client.get(f"/download/{job_id}/file")
            assert second_get.status_code == 200
            assert second_get.content == first_get.content

            manager.remove_job_dir(job_id)


@pytest.mark.asyncio
async def test_playlist_prebuilds_disk_zip_and_emits_packaging_status(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release_tracks = threading.Event()

    def _gated_download_track(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        release_tracks.wait(timeout=5.0)
        _fake_download_track(track, output_dir, on_progress)

    monkeypatch.setattr("app.services.download_manager.download_track", _gated_download_track)

    playlist = PlaylistModel(
        spotify_id=PLAYLIST_ID_1,
        name="Summer Vibes ☀",
        cover_url="",
        creator="Tester",
        length=2,
        tracks=[
            _sample_track(TRACK_ID_1, "Song One", "Artist A"),
            _sample_track(TRACK_ID_2, "Song Two", "Artist B"),
        ],
        duration_seconds=360,
    )

    app = create_app(
        settings=_offline_settings(tmp_path),
        spotify_transport=make_mock_spotify_transport(playlists=[playlist]),
    )
    try:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                post_res = await client.post(
                    "/download/playlist",
                    json={
                        "spotify_id": playlist.spotify_id,
                        "track_ids": [t.spotify_id for t in playlist.tracks],
                    },
                )
                assert post_res.status_code == 200
                job_id = post_res.json()["job_id"]

                manager = app.state.download_manager
                seen_statuses: list[str] = []
                async with manager.subscribe_job(job_id) as subscription:
                    release_tracks.set()
                    while True:
                        msg = await asyncio.wait_for(subscription.get(), timeout=5.0)
                        if msg is None:
                            break
                        status_val = str(msg["status"])
                        seen_statuses.append(status_val)
                        if status_val == DownloadStatus.DOWNLOADING.value:
                            assert float(msg["overall_progress"]) <= 95.0  # type: ignore[arg-type]
                        if status_val == DownloadStatus.PACKAGING.value:
                            assert float(msg["overall_progress"]) == 97.0  # type: ignore[arg-type]

                assert DownloadStatus.PACKAGING.value in seen_statuses
                assert seen_statuses[-1] == DownloadStatus.COMPLETED.value

                job = manager.get_job(job_id)
                assert job is not None
                assert job.filename == "Summer Vibes.zip"
                assert job.file_size is not None and job.file_size > 8000
                assert job.expires_at is not None

                # Serving pre-built ZIP from disk works repeatedly and contains both MP3s
                res1 = await client.get(f"/download/{job_id}/file")
                assert res1.status_code == 200
                assert res1.headers["content-type"] == "application/zip"
                assert res1.headers["x-content-type-options"] == "nosniff"
                assert int(res1.headers["content-length"]) == job.file_size

                res2 = await client.get(f"/download/{job_id}/file")
                assert res2.status_code == 200
                assert res2.content == res1.content

                tmp_zip = Path(manager.get_job_dir(job_id) or "") / "_archive.zip"
                with zipfile.ZipFile(tmp_zip, "r") as zf:
                    names = sorted(zf.namelist())
                assert names == ["Song One - Artist A.mp3", "Song Two - Artist B.mp3"]

                manager.remove_job_dir(job_id)
    finally:
        release_tracks.set()


def test_websocket_reconnect_after_completion_returns_snapshot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.services.download_manager.download_track", _fake_download_track)

    track = _sample_track(TRACK_ID_WS, "Reconnect Track", "Artist WS")
    app = create_app(
        settings=_offline_settings(tmp_path),
        spotify_transport=make_mock_spotify_transport(tracks=[track]),
    )
    with TestClient(app) as client:
        post_res = client.post("/download/track", json={"spotify_id": track.spotify_id})
        assert post_res.status_code == 200
        job_id = post_res.json()["job_id"]

        # First WS drains updates until completion
        with client.websocket_connect(f"/download/{job_id}/status") as ws:
            last_msg = None
            while True:
                try:
                    last_msg = ws.receive_json()
                except WebSocketDisconnect:
                    break
            assert last_msg is not None
            assert last_msg["status"] == "completed"

        # Second WS reconnect after completion still gets completed snapshot
        with client.websocket_connect(f"/download/{job_id}/status") as ws:
            snapshot = ws.receive_json()
            assert snapshot["status"] == "completed"
            assert snapshot["filename"] == "Reconnect Track - Artist WS.mp3"

        app.state.download_manager.remove_job_dir(job_id)
