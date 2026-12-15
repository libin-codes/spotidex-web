import asyncio
import threading
import time
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import Settings
from app.errors import ServiceUnavailableError
from app.main import create_app
from app.models import (
    DownloadJobType,
    DownloadStatus,
    PlaylistModel,
    TrackDownloadStatus,
    TrackModel,
)
from app.services.cleanup import CleanupManager
from app.services.download_manager import DownloadManager
from app.services.downloader import _sanitize_filename_part
from app.services.event_broker import EventBroker, InMemoryEventBroker
from app.services.job_store import InMemoryJobRepository, JobRepository
from tests.conftest import make_mock_spotify_transport, make_stub_downloader

TRACK_ID_0 = "TrackZero0000000000000"
TRACK_ID_1 = "TrackOne00000000000001"
TRACK_ID_2 = "TrackTwo00000000000002"
TRACK_ID_3 = "TrackThree000000000003"
FAIL_TRACK_ID = "FailTrack0000000000001"
CANCEL_TRACK_ID = "CancelTrack00000000001"
PLAYLIST_ID_FANOUT = "PlaylistFanout00000001"
PLAYLIST_ID_CANCEL = "PlaylistCancel00000001"


def _offline_settings(tmp_path: Path, **overrides: object) -> Settings:
    base: dict[str, object] = {
        "client_id": "test-client-id",
        "client_secret": "test-client-secret",
        "temp_dir": tmp_path / "tmp",
        "cache_db_path": tmp_path / "cache" / "cache.sqlite3",
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)  # type: ignore[arg-type]


def _write_fake_mp3(track: TrackModel, output_dir: str) -> None:
    safe_name = _sanitize_filename_part(track.name) or "track"
    safe_artist = _sanitize_filename_part(track.artists[0]) if track.artists else ""
    stem = f"{safe_name} - {safe_artist}" if safe_artist else safe_name
    (Path(output_dir) / f"{stem}.mp3").write_bytes(b"ID3" + b"\x00" * 1024)


def _sample_track(
    spotify_id: str = TRACK_ID_1,
    name: str = "Night Drive",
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


class _ManualClock:
    def __init__(self, initial: float = 1000.0) -> None:
        self._now = initial

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


def test_job_repository_protocol_tombstone_and_bounded_eviction() -> None:
    clock = _ManualClock()
    repo = InMemoryJobRepository(max_jobs=2, max_tombstones=2, clock=clock)
    assert isinstance(repo, JobRepository)
    assert not hasattr(repo, "increment_completed")
    assert not hasattr(repo, "increment_failed")

    created = repo.create("My Track", DownloadJobType.TRACK, [_sample_track()])
    assert created.status == DownloadStatus.PENDING
    assert repo.active_job_count() == 1
    assert repo.stored_job_count() == 1

    updated = repo.set_status(created.job_id, DownloadStatus.DOWNLOADING)
    assert updated is not None and updated.status == DownloadStatus.DOWNLOADING

    updated = repo.update_track_progress(created.job_id, 0, TrackDownloadStatus.DOWNLOADING, 50.0)
    assert updated is not None and updated.overall_progress == 50.0

    updated = repo.mark_track_completed(created.job_id, 0)
    assert updated is not None and updated.completed == 1

    completed = repo.set_status(created.job_id, DownloadStatus.COMPLETED)
    assert completed is not None and completed.overall_progress == 100.0
    assert repo.active_job_count() == 0

    # Tombstoning compacts track payload and retains metadata until TTL expires
    assert repo.is_tombstoned(created.job_id) is False
    assert repo.tombstone(created.job_id, ttl_seconds=60.0) is True
    assert repo.is_tombstoned(created.job_id) is True
    tombstone_view = repo.get(created.job_id)
    assert tombstone_view is not None
    assert tombstone_view.status == DownloadStatus.COMPLETED
    assert tombstone_view.tracks == []
    assert repo.stored_job_count() == 1

    # Once tombstone TTL expires, job is evicted completely from RAM
    clock.advance(60.0)
    assert repo.is_tombstoned(created.job_id) is False
    assert repo.get(created.job_id) is None
    assert repo.stored_job_count() == 0

    # Active capacity bound rejects excess concurrent active jobs
    j1 = repo.create("Job 1", DownloadJobType.TRACK, [_sample_track("t1")])
    j2 = repo.create("Job 2", DownloadJobType.TRACK, [_sample_track("t2")])
    with pytest.raises(ServiceUnavailableError):
        repo.create("Job 3", DownloadJobType.TRACK, [_sample_track("t3")])

    # Tombstone capacity bound evicts oldest tombstone FIFO
    repo.set_status(j1.job_id, DownloadStatus.FAILED)
    repo.tombstone(j1.job_id, ttl_seconds=60.0)
    repo.set_status(j2.job_id, DownloadStatus.CANCELLED)
    repo.tombstone(j2.job_id, ttl_seconds=60.0)
    j3 = repo.create("Job 3", DownloadJobType.TRACK, [_sample_track("t3")])
    repo.set_status(j3.job_id, DownloadStatus.FAILED)
    repo.tombstone(j3.job_id, ttl_seconds=60.0)

    assert repo.get(j1.job_id) is None
    assert repo.get(j2.job_id) is not None
    assert repo.get(j3.job_id) is not None
    assert repo.stored_job_count() == 2


async def test_event_broker_fans_out_bounds_queues_and_tracks_subscribers() -> None:
    broker = InMemoryEventBroker(max_queue_size=2, max_subscribers_per_job=3)
    assert isinstance(broker, EventBroker)
    assert broker.subscriber_count("job-1") == 0

    async with broker.subscribe("job-1") as sub_a, broker.subscribe("job-1") as sub_b:
        assert broker.subscriber_count("job-1") == 2

        # Publish more events than max_queue_size without draining: oldest dropped, newest kept
        broker.publish("job-1", {"status": "downloading", "overall_progress": 10.0})
        broker.publish("job-1", {"status": "downloading", "overall_progress": 50.0})
        broker.publish("job-1", {"status": "completed", "overall_progress": 100.0})
        broker.close_job("job-1")

        # close_job clears tracked subscribers immediately
        assert broker.subscriber_count("job-1") == 0

        # Both subscribers independently receive newest terminal state followed by None sentinel
        a_msgs: list[dict[str, object]] = []
        while (msg := await asyncio.wait_for(sub_a.get(), timeout=1.0)) is not None:
            a_msgs.append(msg)

        b_msgs: list[dict[str, object]] = []
        while (msg := await asyncio.wait_for(sub_b.get(), timeout=1.0)) is not None:
            b_msgs.append(msg)

        assert a_msgs[-1] == {"status": "completed", "overall_progress": 100.0}
        assert b_msgs[-1] == {"status": "completed", "overall_progress": 100.0}
        assert len(a_msgs) <= 2
        assert len(b_msgs) <= 2

    # Unsubscribing cleans up all internal broker entries
    assert broker.subscriber_count("job-1") == 0
    assert broker.tracked_job_count() == 0


def test_websocket_unknown_job_accepts_before_closing_with_4004(tmp_path: Path) -> None:
    app = create_app(settings=_offline_settings(tmp_path))
    with TestClient(app) as client:
        # Handshake must be accepted before the server closes with code 4004
        with (
            client.websocket_connect("/download/does-not-exist/status") as ws,
            pytest.raises(WebSocketDisconnect) as exc_info,
        ):
            ws.receive_json()
        assert exc_info.value.code == 4004


def test_websocket_mid_download_reconnect_receives_immediate_snapshot_and_live_updates(
    tmp_path: Path,
) -> None:
    reached_midpoint = threading.Event()
    release_download = threading.Event()

    def _pausing_download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        on_progress(40.0)
        reached_midpoint.set()
        release_download.wait(timeout=5.0)
        on_progress(97.0)
        _write_fake_mp3(track, output_dir)

    track = _sample_track()
    app = create_app(
        settings=_offline_settings(tmp_path),
        spotify_transport=make_mock_spotify_transport(tracks=[track]),
        track_downloader=make_stub_downloader(_pausing_download),
    )

    with TestClient(app) as client:
        try:
            post_res = client.post("/download/track", json={"spotify_id": track.spotify_id})
            assert post_res.status_code == 200
            job_id = post_res.json()["job_id"]
            assert reached_midpoint.wait(timeout=2.0)

            # First connection observes mid-download snapshot and drops mid-flight
            with client.websocket_connect(f"/download/{job_id}/status") as ws1:
                first_snapshot = ws1.receive_json()
                assert first_snapshot["job_id"] == job_id
                assert first_snapshot["status"] == "downloading"
                # Wait briefly if 40% callback is still being dispatched
                if first_snapshot["overall_progress"] < 40.0:
                    next_msg = ws1.receive_json()
                    assert next_msg["overall_progress"] >= 40.0

            # Idle client disconnect must immediately release its subscriber slot
            deadline = time.monotonic() + 2.0
            while (
                time.monotonic() < deadline and app.state.event_broker.subscriber_count(job_id) > 0
            ):
                time.sleep(0.01)
            assert app.state.event_broker.subscriber_count(job_id) == 0

            # Second connection (reconnect mid-download) immediately gets current snapshot
            with client.websocket_connect(f"/download/{job_id}/status") as ws2:
                reconnect_snapshot = ws2.receive_json()
                assert reconnect_snapshot["job_id"] == job_id
                assert reconnect_snapshot["status"] == "downloading"
                assert reconnect_snapshot["overall_progress"] >= 40.0

                release_download.set()

                statuses: list[str] = [reconnect_snapshot["status"]]
                last_msg = reconnect_snapshot
                while True:
                    try:
                        msg = ws2.receive_json()
                    except WebSocketDisconnect:
                        break
                    if msg.get("type") == "ping":
                        continue
                    last_msg = msg
                    statuses.append(msg["status"])

                assert statuses[-1] == "completed"
                assert last_msg["overall_progress"] == 100.0
                assert last_msg["filename"] == "Night Drive - Artist One.mp3"
        finally:
            release_download.set()


def test_websocket_fans_out_updates_to_multiple_concurrent_subscribers(
    tmp_path: Path,
) -> None:
    started = threading.Event()
    release = threading.Event()

    def _pausing_download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        on_progress(25.0)
        started.set()
        release.wait(timeout=5.0)
        on_progress(97.0)
        _write_fake_mp3(track, output_dir)

    playlist = PlaylistModel(
        spotify_id=PLAYLIST_ID_FANOUT,
        name="Fanout Playlist",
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
        track_downloader=make_stub_downloader(_pausing_download),
    )

    with TestClient(app) as client:
        try:
            post_res = client.post(
                "/download/playlist",
                json={"spotify_id": playlist.spotify_id},
            )
            assert post_res.status_code == 200
            job_id = post_res.json()["job_id"]
            assert started.wait(timeout=2.0)

            with (
                client.websocket_connect(f"/download/{job_id}/status") as ws1,
                client.websocket_connect(f"/download/{job_id}/status") as ws2,
            ):
                snap1 = ws1.receive_json()
                snap2 = ws2.receive_json()
                assert snap1["job_id"] == job_id
                assert snap2["job_id"] == job_id
                assert app.state.event_broker.subscriber_count(job_id) == 2

                release.set()

                def _drain(ws: object) -> list[str]:
                    seen: list[str] = []
                    while True:
                        try:
                            msg = ws.receive_json()  # type: ignore[attr-defined]
                        except WebSocketDisconnect:
                            break
                        if msg.get("type") == "ping":
                            continue
                        seen.append(str(msg["status"]))
                    return seen

                statuses_1 = _drain(ws1)
                statuses_2 = _drain(ws2)

                assert "packaging" in statuses_1
                assert "packaging" in statuses_2
                assert statuses_1[-1] == "completed"
                assert statuses_2[-1] == "completed"

            assert app.state.event_broker.subscriber_count(job_id) == 0
            assert app.state.event_broker.tracked_job_count() == 0
        finally:
            release.set()


def test_websocket_sends_periodic_ping_heartbeats_and_responds_to_client_ping(
    tmp_path: Path,
) -> None:
    started = threading.Event()
    release = threading.Event()

    def _pausing_download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        started.set()
        release.wait(timeout=5.0)
        _write_fake_mp3(track, output_dir)

    track = _sample_track()
    app = create_app(
        settings=_offline_settings(tmp_path, ws_heartbeat_interval_seconds=0.05),
        spotify_transport=make_mock_spotify_transport(tracks=[track]),
        track_downloader=make_stub_downloader(_pausing_download),
    )

    with TestClient(app) as client:
        try:
            post_res = client.post("/download/track", json={"spotify_id": track.spotify_id})
            assert post_res.status_code == 200
            job_id = post_res.json()["job_id"]
            assert started.wait(timeout=2.0)

            with client.websocket_connect(f"/download/{job_id}/status") as ws:
                snapshot = ws.receive_json()
                assert snapshot["job_id"] == job_id

                # Wait for server-initiated ping heartbeat (skipping any initial status transition)
                saw_server_ping = False
                for _ in range(5):
                    frame = ws.receive_json()
                    if frame == {"type": "ping"}:
                        saw_server_ping = True
                        break
                assert saw_server_ping

                # Client pong is accepted cleanly and client ping receives server pong
                ws.send_json({"type": "pong"})
                ws.send_json({"type": "ping"})
                saw_server_pong = False
                for _ in range(5):
                    frame = ws.receive_json()
                    if frame == {"type": "pong"}:
                        saw_server_pong = True
                        break
                assert saw_server_pong

                release.set()

                final_status = None
                while True:
                    try:
                        frame = ws.receive_json()
                    except WebSocketDisconnect:
                        break
                    if frame.get("type") in ("ping", "pong"):
                        continue
                    final_status = frame["status"]
                assert final_status == "completed"
        finally:
            release.set()


async def test_http_status_fallback_returns_snapshots_and_structured_404(
    tmp_path: Path,
) -> None:
    reached_midpoint = threading.Event()
    release = threading.Event()

    def _pausing_download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        on_progress(45.0)
        reached_midpoint.set()
        release.wait(timeout=5.0)
        on_progress(97.0)
        _write_fake_mp3(track, output_dir)

    track = _sample_track()
    app = create_app(
        settings=_offline_settings(tmp_path),
        spotify_transport=make_mock_spotify_transport(tracks=[track]),
        track_downloader=make_stub_downloader(_pausing_download),
    )

    try:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                missing_res = await client.get("/download/unknown-job-id")
                assert missing_res.status_code == 404
                assert missing_res.json() == {
                    "detail": "Download Job not found",
                    "code": "not_found",
                }

                post_res = await client.post(
                    "/download/track",
                    json={"spotify_id": track.spotify_id},
                )
                assert post_res.status_code == 200
                job_id = post_res.json()["job_id"]

                for _ in range(50):
                    if reached_midpoint.is_set():
                        break
                    await asyncio.sleep(0.02)
                assert reached_midpoint.is_set()

                # Give event loop a turn to apply call_soon_threadsafe progress update
                in_flight_body: dict[str, object] = {}
                for _ in range(25):
                    status_res = await client.get(f"/download/{job_id}")
                    assert status_res.status_code == 200
                    in_flight_body = status_res.json()
                    if float(in_flight_body["overall_progress"]) >= 45.0:  # type: ignore[arg-type]
                        break
                    await asyncio.sleep(0.02)

                assert in_flight_body["job_id"] == job_id
                assert in_flight_body["status"] == "downloading"
                assert float(in_flight_body["overall_progress"]) >= 45.0  # type: ignore[arg-type]

                release.set()

                completed_body: dict[str, object] = {}
                for _ in range(50):
                    status_res = await client.get(f"/download/{job_id}")
                    assert status_res.status_code == 200
                    completed_body = status_res.json()
                    if completed_body["status"] == "completed":
                        break
                    await asyncio.sleep(0.02)

                assert completed_body["status"] == "completed"
                assert completed_body["overall_progress"] == 100.0
                assert completed_body["filename"] == "Night Drive - Artist One.mp3"
                assert completed_body["file_size"] == 1027
                assert completed_body["expires_at"] is not None
    finally:
        release.set()


def test_delete_cancels_in_flight_job_notifies_subscribers_and_stops_remaining_tracks(
    tmp_path: Path,
) -> None:
    started_tracks: list[str] = []
    first_started = threading.Event()
    first_exited = threading.Event()
    release_first = threading.Event()

    def _gated_download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        started_tracks.append(track.spotify_id)
        on_progress(30.0)
        first_started.set()
        try:
            release_first.wait(timeout=5.0)
            _write_fake_mp3(track, output_dir)
        except OSError:
            pass
        finally:
            first_exited.set()

    playlist = PlaylistModel(
        spotify_id=PLAYLIST_ID_CANCEL,
        name="Cancel Playlist",
        cover_url="",
        creator="Tester",
        length=4,
        tracks=[
            _sample_track(TRACK_ID_0, "Track Zero", "Artist A"),
            _sample_track(TRACK_ID_1, "Track One", "Artist B"),
            _sample_track(TRACK_ID_2, "Track Two", "Artist C"),
            _sample_track(TRACK_ID_3, "Track Three", "Artist D"),
        ],
        duration_seconds=720,
    )

    app = create_app(
        settings=_offline_settings(tmp_path, max_per_job_concurrent_tracks=1),
        spotify_transport=make_mock_spotify_transport(playlists=[playlist]),
        track_downloader=make_stub_downloader(_gated_download),
    )
    with TestClient(app) as client:
        try:
            post_res = client.post(
                "/download/playlist",
                json={"spotify_id": playlist.spotify_id},
            )
            assert post_res.status_code == 200
            job_id = post_res.json()["job_id"]
            assert first_started.wait(timeout=2.0)

            job_dir_str = app.state.download_manager.get_job_dir(job_id)
            assert job_dir_str is not None
            job_dir = Path(job_dir_str)
            assert job_dir.is_dir()

            with (
                client.websocket_connect(f"/download/{job_id}/status") as ws1,
                client.websocket_connect(f"/download/{job_id}/status") as ws2,
            ):
                ws1.receive_json()
                ws2.receive_json()

                del_res = client.delete(f"/download/{job_id}")
                assert del_res.status_code == 200
                cancelled_body = del_res.json()
                assert cancelled_body["job_id"] == job_id
                assert cancelled_body["status"] == "cancelled"

                def _drain_final_status(ws: object) -> str | None:
                    last_status: str | None = None
                    while True:
                        try:
                            frame = ws.receive_json()  # type: ignore[attr-defined]
                        except WebSocketDisconnect:
                            break
                        if frame.get("type") in ("ping", "pong"):
                            continue
                        last_status = str(frame["status"])
                    return last_status

                assert _drain_final_status(ws1) == "cancelled"
                assert _drain_final_status(ws2) == "cancelled"

            # Subsequent HTTP status poll sees cancelled; file download returns 409 conflict
            status_res = client.get(f"/download/{job_id}")
            assert status_res.status_code == 200
            assert status_res.json()["status"] == "cancelled"

            file_res = client.get(f"/download/{job_id}/file")
            assert file_res.status_code == 409
            assert file_res.json()["code"] == "conflict"

            # Repeated DELETE on already-cancelled job is idempotent
            del_again = client.delete(f"/download/{job_id}")
            assert del_again.status_code == 200
            assert del_again.json()["status"] == "cancelled"

            # Release the first track thread and verify remaining queued tracks never start
            release_first.set()
            assert first_exited.wait(timeout=2.0)
            assert started_tracks == [TRACK_ID_0]
            assert not job_dir.exists()
            assert app.state.event_broker.subscriber_count(job_id) == 0
        finally:
            release_first.set()


async def test_delete_unknown_and_completed_job_returns_404_and_409(
    tmp_path: Path,
) -> None:
    def _instant_download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        on_progress(97.0)
        _write_fake_mp3(track, output_dir)

    track = _sample_track()
    app = create_app(
        settings=_offline_settings(tmp_path),
        spotify_transport=make_mock_spotify_transport(tracks=[track]),
        track_downloader=make_stub_downloader(_instant_download),
    )

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            not_found_res = await client.delete("/download/no-such-job")
            assert not_found_res.status_code == 404
            assert not_found_res.json() == {
                "detail": "Download Job not found",
                "code": "not_found",
            }

            post_res = await client.post("/download/track", json={"spotify_id": track.spotify_id})
            assert post_res.status_code == 200
            job_id = post_res.json()["job_id"]

            for _ in range(50):
                status_res = await client.get(f"/download/{job_id}")
                if status_res.json()["status"] == "completed":
                    break
                await asyncio.sleep(0.02)

            conflict_res = await client.delete(f"/download/{job_id}")
            assert conflict_res.status_code == 409
            assert conflict_res.json()["code"] == "conflict"

            # Completed Artifact remains downloadable
            file_res = await client.get(f"/download/{job_id}/file")
            assert file_res.status_code == 200


def test_completed_job_tombstone_returns_410_then_fully_evicts_from_ram(
    tmp_path: Path,
) -> None:
    def _instant_download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        on_progress(97.0)
        _write_fake_mp3(track, output_dir)

    repo = InMemoryJobRepository()
    broker = InMemoryEventBroker()
    cleanup = CleanupManager(temp_dir=tmp_path / "tmp", artifact_ttl_seconds=0.05)
    manager = DownloadManager(
        job_repository=repo,
        event_broker=broker,
        cleanup=cleanup,
        tombstone_ttl_seconds=0.25,
        track_downloader=make_stub_downloader(_instant_download),
    )
    track = _sample_track()
    app = create_app(
        settings=_offline_settings(tmp_path),
        download_manager=manager,
        spotify_transport=make_mock_spotify_transport(tracks=[track]),
    )

    with TestClient(app) as client:
        post_res = client.post("/download/track", json={"spotify_id": track.spotify_id})
        assert post_res.status_code == 200
        job_id = post_res.json()["job_id"]

        # Wait for job completion
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            res = client.get(f"/download/{job_id}")
            if res.status_code == 200 and res.json()["status"] == "completed":
                break
            time.sleep(0.01)

        # While Artifact is live, file download succeeds and full tracks list is present
        live_status = client.get(f"/download/{job_id}")
        assert live_status.status_code == 200
        assert len(live_status.json()["tracks"]) == 1
        assert client.get(f"/download/{job_id}/file").status_code == 200

        # Wait for Artifact TTL to expire into the tombstone window
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and manager.get_job_dir(job_id) is not None:
            time.sleep(0.01)
        assert manager.get_job_dir(job_id) is None

        # During tombstone window: GET/HEAD /file return 410 Gone, WS closes 4004
        expired_file = client.get(f"/download/{job_id}/file")
        assert expired_file.status_code == 410
        assert expired_file.json() == {
            "detail": "Artifact expired",
            "code": "artifact_expired",
        }
        assert client.head(f"/download/{job_id}/file").status_code == 410

        with (
            client.websocket_connect(f"/download/{job_id}/status") as ws,
            pytest.raises(WebSocketDisconnect) as expired_ws_exc,
        ):
            ws.receive_json()
        assert expired_ws_exc.value.code == 4004

        tombstone_status = client.get(f"/download/{job_id}")
        assert tombstone_status.status_code == 200
        assert tombstone_status.json()["status"] == "completed"
        assert tombstone_status.json()["tracks"] == []

        # Wait for proactive background tombstone eviction timer to free all RAM
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and repo.stored_job_count() > 0:
            time.sleep(0.02)

        assert repo.stored_job_count() == 0
        assert broker.tracked_job_count() == 0

        # After tombstone expiry, HTTP returns 404 and WebSocket closes with 4004
        assert client.get(f"/download/{job_id}").status_code == 404
        assert client.get(f"/download/{job_id}/file").status_code == 404
        with (
            client.websocket_connect(f"/download/{job_id}/status") as ws,
            pytest.raises(WebSocketDisconnect) as exc_info,
        ):
            ws.receive_json()
        assert exc_info.value.code == 4004


def test_failed_and_cancelled_jobs_retain_tombstone_then_evict_from_ram(
    tmp_path: Path,
) -> None:
    clock = _ManualClock()
    repo = InMemoryJobRepository(clock=clock)
    broker = InMemoryEventBroker()
    cleanup = CleanupManager(temp_dir=tmp_path / "tmp", artifact_ttl_seconds=300)
    fail_track = _sample_track(FAIL_TRACK_ID, "Failing Track")
    cancel_track = _sample_track(CANCEL_TRACK_ID, "Cancelling Track")

    started_cancel = threading.Event()
    release_cancel = threading.Event()

    def _mode_download(
        track: TrackModel,
        _output_dir: str,
        _on_progress: Callable[[float], None],
    ) -> None:
        if track.spotify_id == FAIL_TRACK_ID:
            raise RuntimeError("synthetic extraction failure")
        started_cancel.set()
        release_cancel.wait(timeout=5.0)

    manager = DownloadManager(
        job_repository=repo,
        event_broker=broker,
        cleanup=cleanup,
        tombstone_ttl_seconds=300.0,
        track_downloader=make_stub_downloader(_mode_download),
    )
    app = create_app(
        settings=_offline_settings(tmp_path),
        download_manager=manager,
        spotify_transport=make_mock_spotify_transport(tracks=[fail_track, cancel_track]),
    )

    with TestClient(app) as client:
        try:
            # 1. Failed job enters tombstone window immediately upon failing
            fail_res = client.post(
                "/download/track",
                json={"spotify_id": fail_track.spotify_id},
            )
            assert fail_res.status_code == 200
            fail_job_id = fail_res.json()["job_id"]

            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                res = client.get(f"/download/{fail_job_id}")
                if res.status_code == 200 and res.json()["status"] == "failed":
                    break
                time.sleep(0.01)

            fail_status = client.get(f"/download/{fail_job_id}")
            assert fail_status.status_code == 200
            fail_payload = fail_status.json()
            assert fail_payload["status"] == "failed"
            assert len(fail_payload["tracks"]) == 1
            assert fail_payload["tracks"][0]["spotify_id"] == fail_track.spotify_id
            assert fail_payload["tracks"][0]["status"] == "failed"
            assert fail_payload["tracks"][0]["error"] == "Audio download failed"
            assert client.get(f"/download/{fail_job_id}/file").status_code == 409

            # WS reconnect on a failed job during tombstone window also recovers per-track errors
            with client.websocket_connect(f"/download/{fail_job_id}/status") as fail_ws:
                ws_fail_snapshot = fail_ws.receive_json()
                assert ws_fail_snapshot["status"] == "failed"
                assert len(ws_fail_snapshot["tracks"]) == 1
                assert ws_fail_snapshot["tracks"][0]["error"] == "Audio download failed"

            # 2. Cancelled job enters tombstone window immediately upon DELETE
            cancel_post = client.post(
                "/download/track",
                json={"spotify_id": cancel_track.spotify_id},
            )
            assert cancel_post.status_code == 200
            cancel_job_id = cancel_post.json()["job_id"]
            assert started_cancel.wait(timeout=2.0)

            del_res = client.delete(f"/download/{cancel_job_id}")
            assert del_res.status_code == 200
            assert del_res.json()["status"] == "cancelled"
            release_cancel.set()

            cancel_status = client.get(f"/download/{cancel_job_id}")
            assert cancel_status.status_code == 200
            assert cancel_status.json()["status"] == "cancelled"
            assert cancel_status.json()["tracks"] == []

            assert repo.stored_job_count() == 2

            # 3. Advance clock past tombstone TTL -> both fully evicted from RAM
            clock.advance(300.0)
            assert client.get(f"/download/{fail_job_id}").status_code == 404
            assert client.get(f"/download/{cancel_job_id}").status_code == 404
            assert repo.stored_job_count() == 0
            assert broker.tracked_job_count() == 0

            for evicted_id in (fail_job_id, cancel_job_id):
                with (
                    client.websocket_connect(f"/download/{evicted_id}/status") as ws,
                    pytest.raises(WebSocketDisconnect) as exc_info,
                ):
                    ws.receive_json()
                assert exc_info.value.code == 4004
        finally:
            release_cancel.set()


def test_websocket_enforces_bounded_subscriber_cap_with_1013(
    tmp_path: Path,
) -> None:
    started = threading.Event()
    release = threading.Event()

    def _pausing_download(
        track: TrackModel,
        output_dir: str,
        _on_progress: Callable[[float], None],
    ) -> None:
        started.set()
        release.wait(timeout=5.0)
        _write_fake_mp3(track, output_dir)

    broker = InMemoryEventBroker(max_subscribers_per_job=1)
    track = _sample_track()
    app = create_app(
        settings=_offline_settings(tmp_path),
        event_broker=broker,
        spotify_transport=make_mock_spotify_transport(tracks=[track]),
        track_downloader=make_stub_downloader(_pausing_download),
    )

    with TestClient(app) as client:
        try:
            post_res = client.post("/download/track", json={"spotify_id": track.spotify_id})
            assert post_res.status_code == 200
            job_id = post_res.json()["job_id"]
            assert started.wait(timeout=2.0)

            with client.websocket_connect(f"/download/{job_id}/status") as ws1:
                assert ws1.receive_json()["job_id"] == job_id
                assert broker.subscriber_count(job_id) == 1

                with (
                    client.websocket_connect(f"/download/{job_id}/status") as ws2,
                    pytest.raises(WebSocketDisconnect) as exc_info,
                ):
                    ws2.receive_json()
                assert exc_info.value.code == 1013

                release.set()
        finally:
            release.set()
