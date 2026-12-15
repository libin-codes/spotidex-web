import asyncio
import io
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.config import Settings
from app.main import create_app
from app.models import DownloadStatus, TrackModel
from app.services.downloader import _sanitize_filename_part

TRACK_ID_1 = "5ER4CebTR7M7JEV9XE5quI"
TRACK_ID_2 = "2TpxZ7JUBn3uw46aR7qd6V"
TRACK_ID_3 = "3n3Ppam7vgaVa1iaRUc9Lp"
TRACK_ID_4 = "4cOdK2wGLETKBW3PvgPWqT"
PLAYLIST_ID = "7DgPQwzEoUVfQYBiMLER9Z"
ALBUM_ID = "5GZWiluhlQ3tpn9gdIxpaT"


def _settings(tmp_path: Path, **overrides: object) -> Settings:
    base: dict[str, object] = {
        "client_id": "test-client-id",
        "client_secret": "test-client-secret",
        "temp_dir": tmp_path / "tmp",
        "cache_db_path": tmp_path / "cache" / "cache.sqlite3",
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)  # type: ignore[arg-type]


def _make_spotify_track_json(
    track_id: str,
    *,
    name: str,
    artists: list[str] | None = None,
    album_name: str = "Authoritative Album",
    album_artists: list[str] | None = None,
    release_date: str = "2024-05-01",
    duration_ms: int = 185_000,
    track_number: int = 1,
    cover_url: str = "https://i.scdn.co/image/authoritative-cover",
) -> dict[str, Any]:
    resolved_artists = artists if artists is not None else ["Authoritative Artist"]
    resolved_album_artists = album_artists if album_artists is not None else resolved_artists
    return {
        "id": track_id,
        "type": "track",
        "is_local": False,
        "name": name,
        "duration_ms": duration_ms,
        "track_number": track_number,
        "artists": [{"name": a} for a in resolved_artists],
        "album": {
            "name": album_name,
            "release_date": release_date,
            "images": [{"url": cover_url}] if cover_url else [],
            "artists": [{"name": a} for a in resolved_album_artists],
        },
    }


def _fake_download_track(
    captured: list[TrackModel] | None = None,
) -> Callable[[TrackModel, str, Callable[[float], None]], None]:
    def _runner(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        if captured is not None:
            captured.append(track)
        on_progress(50.0)
        on_progress(97.0)
        safe_name = _sanitize_filename_part(track.name) or "track"
        safe_artist = _sanitize_filename_part(track.artists[0]) if track.artists else ""
        stem = f"{safe_name} - {safe_artist}" if safe_artist else safe_name
        (Path(output_dir) / f"{stem}.mp3").write_bytes(b"ID3" + b"\x00" * 1024)

    return _runner


async def _wait_for_terminal(client: httpx.AsyncClient, job_id: str) -> dict[str, Any]:
    for _ in range(100):
        res = await client.get(f"/download/{job_id}")
        assert res.status_code == 200
        body: dict[str, Any] = res.json()
        if body["status"] in (
            DownloadStatus.COMPLETED.value,
            DownloadStatus.FAILED.value,
            DownloadStatus.CANCELLED.value,
        ):
            return body
        await asyncio.sleep(0.02)
    raise AssertionError(f"Download Job {job_id} did not reach terminal status")


async def test_post_download_track_accepts_id_only_resolves_authoritative_metadata_and_produces_mp3(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_tracks: list[TrackModel] = []
    monkeypatch.setattr(
        "app.services.download_manager.download_track",
        _fake_download_track(captured_tracks),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if str(request.url) == f"https://api.spotify.com/v1/tracks/{TRACK_ID_1}":
            return httpx.Response(
                200,
                json=_make_spotify_track_json(
                    TRACK_ID_1,
                    name="Effullmee",
                    artists=["Secret Dakota Ring"],
                    album_name="Do Not Leave Baggage All the Way",
                    release_date="2004-06-15",
                    duration_ms=16_500,
                    track_number=7,
                    cover_url="https://i.scdn.co/image/real-cover",
                ),
            )
        return httpx.Response(404)

    app = create_app(
        settings=_settings(tmp_path),
        spotify_transport=httpx.MockTransport(handler),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        post_res = await client.post("/download/track", json={"spotify_id": TRACK_ID_1})
        assert post_res.status_code == 200
        job_id = post_res.json()["job_id"]

        job = await _wait_for_terminal(client, job_id)
        assert job["status"] == "completed"
        assert job["type"] == "track"
        assert job["name"] == "Effullmee"
        assert job["filename"] == "Effullmee - Secret Dakota Ring.mp3"

        assert len(captured_tracks) == 1
        assert captured_tracks[0].spotify_id == TRACK_ID_1
        assert captured_tracks[0].name == "Effullmee"
        assert captured_tracks[0].cover_url == "https://i.scdn.co/image/real-cover"
        assert captured_tracks[0].track_number == 7
        assert captured_tracks[0].album_artists == ["Secret Dakota Ring"]

        file_res = await client.get(f"/download/{job_id}/file")
        assert file_res.status_code == 200
        assert file_res.headers["content-type"] == "audio/mpeg"


@pytest.mark.parametrize(
    ("payload", "expected_status", "expected_code"),
    [
        (
            {
                "spotify_id": TRACK_ID_1,
                "name": "Forged Title",
                "cover_url": "http://169.254.169.254/latest/meta-data/",
                "artists": ["Forged Artist"],
                "album_name": "Forged Album",
                "year": "2026",
                "duration_seconds": 180,
            },
            422,
            "validation_error",
        ),
        (
            {
                "spotify_id": TRACK_ID_1,
                "name": "Forged Title",
                "cover_url": "http://169.254.169.254/latest/meta-data/",
            },
            422,
            "validation_error",
        ),
        (
            {
                "spotify_id": TRACK_ID_1,
                "artists": ["Forged Artist"],
            },
            422,
            "validation_error",
        ),
        ({}, 422, "validation_error"),
        ({"spotify_id": "not-a-valid-spotify-id"}, 400, "invalid_spotify_id"),
        (
            {"spotify_id": "https://open.spotify.com/track/5ER4CebTR7M7JEV9XE5quI"},
            400,
            "invalid_spotify_id",
        ),
        ({"spotify_id": f" {TRACK_ID_1} "}, 400, "invalid_spotify_id"),
    ],
)
async def test_post_download_track_rejects_extra_fields_and_invalid_ids_without_upstream_calls(
    tmp_path: Path,
    payload: dict[str, Any],
    expected_status: int,
    expected_code: str,
) -> None:
    upstream_calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal upstream_calls
        upstream_calls += 1
        return httpx.Response(200, json={})

    app = create_app(
        settings=_settings(tmp_path),
        spotify_transport=httpx.MockTransport(handler),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        res = await client.post("/download/track", json=payload)

    assert res.status_code == expected_status
    body = res.json()
    assert body["code"] == expected_code
    assert isinstance(body["detail"], str) and body["detail"]
    assert upstream_calls == 0


def _make_playlist_json(
    playlist_id: str,
    tracks: list[dict[str, Any]],
    *,
    name: str = "Evening Mix",
    creator: str = "Curator",
) -> dict[str, Any]:
    return {
        "id": playlist_id,
        "name": name,
        "images": [{"url": "https://i.scdn.co/image/playlist-cover"}],
        "owner": {"display_name": creator},
        "tracks": {
            "total": len(tracks),
            "next": None,
            "items": [{"track": track} for track in tracks],
        },
    }


def _make_album_json(
    album_id: str,
    tracks: list[dict[str, Any]],
    *,
    name: str = "Night Album",
    artists: list[str] | None = None,
    release_date: str = "2023-08-12",
) -> dict[str, Any]:
    album_artists = artists if artists is not None else ["Album Band"]
    simplified_tracks = [
        {
            "id": t["id"],
            "type": "track",
            "is_local": False,
            "name": t["name"],
            "duration_ms": t["duration_ms"],
            "track_number": t.get("track_number", idx + 1),
            "artists": t["artists"],
        }
        for idx, t in enumerate(tracks)
    ]
    return {
        "id": album_id,
        "name": name,
        "release_date": release_date,
        "images": [{"url": "https://i.scdn.co/image/album-cover"}],
        "artists": [{"name": a} for a in album_artists],
        "tracks": {
            "total": len(simplified_tracks),
            "next": None,
            "items": simplified_tracks,
        },
    }


async def test_post_download_playlist_cherry_pick_single_track_still_produces_zip_artifact(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_tracks: list[TrackModel] = []
    monkeypatch.setattr(
        "app.services.download_manager.download_track",
        _fake_download_track(captured_tracks),
    )

    playlist_tracks = [
        _make_spotify_track_json(TRACK_ID_1, name="Alpha", artists=["Artist One"]),
        _make_spotify_track_json(TRACK_ID_2, name="Beta", artists=["Artist Two"]),
        _make_spotify_track_json(TRACK_ID_3, name="Gamma", artists=["Artist Three"]),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if str(request.url) == f"https://api.spotify.com/v1/playlists/{PLAYLIST_ID}":
            return httpx.Response(200, json=_make_playlist_json(PLAYLIST_ID, playlist_tracks))
        return httpx.Response(404)

    app = create_app(
        settings=_settings(tmp_path),
        spotify_transport=httpx.MockTransport(handler),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        post_res = await client.post(
            "/download/playlist",
            json={"spotify_id": PLAYLIST_ID, "track_ids": [TRACK_ID_2]},
        )
        assert post_res.status_code == 200
        job_id = post_res.json()["job_id"]

        job = await _wait_for_terminal(client, job_id)
        assert job["status"] == "completed"
        assert job["type"] == "playlist"
        assert job["name"] == "Evening Mix"
        assert job["total"] == 1
        assert job["completed"] == 1
        assert [t["spotify_id"] for t in job["tracks"]] == [TRACK_ID_2]
        assert job["filename"] == "Evening Mix.zip"

        assert [t.spotify_id for t in captured_tracks] == [TRACK_ID_2]

        file_res = await client.get(f"/download/{job_id}/file")
        assert file_res.status_code == 200
        assert file_res.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(file_res.content), "r") as zf:
            assert zf.namelist() == ["Beta - Artist Two.mp3"]


async def test_post_download_album_omitted_and_single_selected_track_both_produce_zip_artifacts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_tracks: list[TrackModel] = []
    monkeypatch.setattr(
        "app.services.download_manager.download_track",
        _fake_download_track(captured_tracks),
    )

    album_tracks = [
        _make_spotify_track_json(TRACK_ID_1, name="Opening", artists=["Band"], track_number=1),
        _make_spotify_track_json(TRACK_ID_2, name="Middle", artists=["Band"], track_number=2),
        _make_spotify_track_json(TRACK_ID_3, name="Finale", artists=["Band"], track_number=3),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if str(request.url) == f"https://api.spotify.com/v1/albums/{ALBUM_ID}":
            return httpx.Response(
                200,
                json=_make_album_json(ALBUM_ID, album_tracks, name="Night Album", artists=["Band"]),
            )
        return httpx.Response(404)

    app = create_app(
        settings=_settings(tmp_path),
        spotify_transport=httpx.MockTransport(handler),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        # 1. Omitted track_ids selects all Album Tracks in order
        all_res = await client.post("/download/album", json={"spotify_id": ALBUM_ID})
        assert all_res.status_code == 200
        all_job_id = all_res.json()["job_id"]
        all_job = await _wait_for_terminal(client, all_job_id)
        assert all_job["status"] == "completed"
        assert all_job["type"] == "album"
        assert all_job["total"] == 3
        assert [t["spotify_id"] for t in all_job["tracks"]] == [
            TRACK_ID_1,
            TRACK_ID_2,
            TRACK_ID_3,
        ]
        all_file = await client.get(f"/download/{all_job_id}/file")
        assert all_file.status_code == 200
        assert all_file.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(all_file.content), "r") as zf:
            assert sorted(zf.namelist()) == [
                "Finale - Band.mp3",
                "Middle - Band.mp3",
                "Opening - Band.mp3",
            ]

        # 2. Single cherry-picked Track from an Album still produces a ZIP Artifact
        one_res = await client.post(
            "/download/album",
            json={"spotify_id": ALBUM_ID, "track_ids": [TRACK_ID_3]},
        )
        assert one_res.status_code == 200
        one_job_id = one_res.json()["job_id"]
        one_job = await _wait_for_terminal(client, one_job_id)
        assert one_job["status"] == "completed"
        assert one_job["type"] == "album"
        assert one_job["total"] == 1
        assert one_job["filename"] == "Night Album.zip"
        one_file = await client.get(f"/download/{one_job_id}/file")
        assert one_file.status_code == 200
        assert one_file.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(one_file.content), "r") as zf:
            assert zf.namelist() == ["Finale - Band.mp3"]


@pytest.mark.parametrize("endpoint", ["/download/playlist", "/download/album"])
@pytest.mark.parametrize(
    "payload",
    [
        {
            "spotify_id": PLAYLIST_ID,
            "name": "Forged Collection",
            "cover_url": "http://169.254.169.254/ssrf",
            "creator": "Attacker",
            "length": 1,
            "tracks": [],
            "duration_seconds": 0,
        },
        {
            "spotify_id": PLAYLIST_ID,
            "track_ids": [TRACK_ID_1],
            "cover_url": "http://127.0.0.1/evil.jpg",
        },
        {},
    ],
)
async def test_post_download_collection_rejects_extra_metadata_fields_without_upstream_calls(
    tmp_path: Path,
    endpoint: str,
    payload: dict[str, Any],
) -> None:
    upstream_calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal upstream_calls
        upstream_calls += 1
        return httpx.Response(200, json={})

    app = create_app(
        settings=_settings(tmp_path),
        spotify_transport=httpx.MockTransport(handler),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        res = await client.post(endpoint, json=payload)

    assert res.status_code == 422
    assert res.json()["code"] == "validation_error"
    assert upstream_calls == 0


async def test_collection_download_deduplicates_request_and_collection_tracks_in_first_seen_order(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_tracks: list[TrackModel] = []
    monkeypatch.setattr(
        "app.services.download_manager.download_track",
        _fake_download_track(captured_tracks),
    )

    playlist_tracks = [
        _make_spotify_track_json(TRACK_ID_1, name="Track One", artists=["Artist A"]),
        _make_spotify_track_json(TRACK_ID_2, name="Track Two", artists=["Artist B"]),
        _make_spotify_track_json(TRACK_ID_1, name="Track One Duplicate", artists=["Artist A"]),
        _make_spotify_track_json(TRACK_ID_3, name="Track Three", artists=["Artist C"]),
        _make_spotify_track_json(TRACK_ID_2, name="Track Two Duplicate", artists=["Artist B"]),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if str(request.url) == f"https://api.spotify.com/v1/playlists/{PLAYLIST_ID}":
            return httpx.Response(200, json=_make_playlist_json(PLAYLIST_ID, playlist_tracks))
        return httpx.Response(404)

    # Cap = 3: 5 entries with duplicates must deduplicate to 3 before checking the cap
    app = create_app(
        settings=_settings(tmp_path, max_tracks_per_job=3),
        spotify_transport=httpx.MockTransport(handler),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        # 1. Explicit track_ids with duplicates preserves first-seen order
        explicit_res = await client.post(
            "/download/playlist",
            json={
                "spotify_id": PLAYLIST_ID,
                "track_ids": [TRACK_ID_3, TRACK_ID_1, TRACK_ID_3, TRACK_ID_2, TRACK_ID_1],
            },
        )
        assert explicit_res.status_code == 200
        explicit_job = await _wait_for_terminal(client, explicit_res.json()["job_id"])
        assert explicit_job["status"] == "completed"
        assert explicit_job["total"] == 3
        assert [t["spotify_id"] for t in explicit_job["tracks"]] == [
            TRACK_ID_3,
            TRACK_ID_1,
            TRACK_ID_2,
        ]
        # Authoritative first-seen Track metadata is preserved from the Collection
        assert [t["name"] for t in explicit_job["tracks"]] == [
            "Track Three",
            "Track One",
            "Track Two",
        ]

        # 2. Omitted track_ids deduplicates duplicate entries inside the Collection in order
        omitted_res = await client.post(
            "/download/playlist",
            json={"spotify_id": PLAYLIST_ID},
        )
        assert omitted_res.status_code == 200
        omitted_job = await _wait_for_terminal(client, omitted_res.json()["job_id"])
        assert omitted_job["status"] == "completed"
        assert omitted_job["total"] == 3
        assert [t["spotify_id"] for t in omitted_job["tracks"]] == [
            TRACK_ID_1,
            TRACK_ID_2,
            TRACK_ID_3,
        ]

        # 3. Explicit null track_ids behaves identically to omitted track_ids
        null_res = await client.post(
            "/download/playlist",
            json={"spotify_id": PLAYLIST_ID, "track_ids": None},
        )
        assert null_res.status_code == 200
        null_job = await _wait_for_terminal(client, null_res.json()["job_id"])
        assert null_job["status"] == "completed"
        assert [t["spotify_id"] for t in null_job["tracks"]] == [
            TRACK_ID_1,
            TRACK_ID_2,
            TRACK_ID_3,
        ]


@pytest.mark.parametrize(
    ("endpoint", "collection_id"),
    [
        ("/download/playlist", PLAYLIST_ID),
        ("/download/album", ALBUM_ID),
    ],
)
async def test_collection_download_rejects_empty_invalid_unknown_and_over_cap_selections(
    tmp_path: Path,
    endpoint: str,
    collection_id: str,
) -> None:
    upstream_calls = 0

    def _track_id(index: int) -> str:
        return f"ValidTrackId0000000{index:03d}"

    three_tracks = [
        _make_spotify_track_json(TRACK_ID_1, name="One", artists=["Artist"]),
        _make_spotify_track_json(TRACK_ID_2, name="Two", artists=["Artist"]),
        _make_spotify_track_json(TRACK_ID_3, name="Three", artists=["Artist"]),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal upstream_calls
        upstream_calls += 1
        if str(request.url) == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if str(request.url) == f"https://api.spotify.com/v1/playlists/{PLAYLIST_ID}":
            return httpx.Response(200, json=_make_playlist_json(PLAYLIST_ID, three_tracks))
        if str(request.url) == f"https://api.spotify.com/v1/albums/{ALBUM_ID}":
            return httpx.Response(200, json=_make_album_json(ALBUM_ID, three_tracks))
        return httpx.Response(404)

    # First check default cap (50) rejection without upstream calls
    default_app = create_app(
        settings=_settings(tmp_path / "default"),
        spotify_transport=httpx.MockTransport(handler),
    )
    async with (
        default_app.router.lifespan_context(default_app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=default_app),
            base_url="http://test",
        ) as client,
    ):
        over_default_cap = await client.post(
            endpoint,
            json={"spotify_id": collection_id, "track_ids": [_track_id(i) for i in range(51)]},
        )
        assert over_default_cap.status_code == 422
        assert over_default_cap.json()["code"] == "track_limit_exceeded"
        assert "50" in over_default_cap.json()["detail"]
        assert upstream_calls == 0

    # Now check custom cap (2), invalid IDs, empty selections, and unknown Track membership
    app = create_app(
        settings=_settings(tmp_path / "custom", max_tracks_per_job=2),
        spotify_transport=httpx.MockTransport(handler),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        # 1. Invalid Collection ID -> 400 without upstream calls
        bad_col = await client.post(endpoint, json={"spotify_id": "invalid-collection-id"})
        assert bad_col.status_code == 400
        assert bad_col.json()["code"] == "invalid_spotify_id"

        # 2. Explicit empty track_ids -> 422 without upstream calls
        empty_sel = await client.post(
            endpoint,
            json={"spotify_id": collection_id, "track_ids": []},
        )
        assert empty_sel.status_code == 422
        assert empty_sel.json()["code"] == "empty_selection"

        # 3. Invalid Track ID inside track_ids -> 400 without upstream calls
        bad_track_id = await client.post(
            endpoint,
            json={"spotify_id": collection_id, "track_ids": [TRACK_ID_1, "not-valid!"]},
        )
        assert bad_track_id.status_code == 400
        assert bad_track_id.json()["code"] == "invalid_spotify_id"

        # 4. Explicit track_ids exceeding configured cap (2) -> 422 without upstream calls
        over_custom_cap = await client.post(
            endpoint,
            json={"spotify_id": collection_id, "track_ids": [TRACK_ID_1, TRACK_ID_2, TRACK_ID_3]},
        )
        assert over_custom_cap.status_code == 422
        assert over_custom_cap.json()["code"] == "track_limit_exceeded"
        assert upstream_calls == 0

        # 5. Track ID not belonging to the Collection -> 422, zero jobs created
        unknown_member = await client.post(
            endpoint,
            json={"spotify_id": collection_id, "track_ids": [TRACK_ID_1, TRACK_ID_4]},
        )
        assert unknown_member.status_code == 422
        assert unknown_member.json()["code"] == "track_not_in_collection"

        # 6. Omitted track_ids on 3-Track Collection with cap=2 -> 422, zero jobs created
        omitted_over_cap = await client.post(endpoint, json={"spotify_id": collection_id})
        assert omitted_over_cap.status_code == 422
        assert omitted_over_cap.json()["code"] == "track_limit_exceeded"

        assert app.state.job_repository.stored_job_count() == 0


@pytest.mark.parametrize(
    ("endpoint", "collection_id"),
    [
        ("/download/playlist", PLAYLIST_ID),
        ("/download/album", ALBUM_ID),
    ],
)
async def test_collection_download_rejects_empty_collection_with_omitted_track_ids(
    tmp_path: Path,
    endpoint: str,
    collection_id: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if str(request.url) == f"https://api.spotify.com/v1/playlists/{PLAYLIST_ID}":
            return httpx.Response(200, json=_make_playlist_json(PLAYLIST_ID, []))
        if str(request.url) == f"https://api.spotify.com/v1/albums/{ALBUM_ID}":
            return httpx.Response(200, json=_make_album_json(ALBUM_ID, []))
        return httpx.Response(404)

    app = create_app(
        settings=_settings(tmp_path),
        spotify_transport=httpx.MockTransport(handler),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        res = await client.post(endpoint, json={"spotify_id": collection_id})
        assert res.status_code == 422
        assert res.json()["code"] == "empty_selection"
        assert app.state.job_repository.stored_job_count() == 0


async def test_download_endpoints_propagate_spotify_not_found_rate_limit_and_unconfigured_503(
    tmp_path: Path,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if str(request.url) == f"https://api.spotify.com/v1/tracks/{TRACK_ID_2}":
            return httpx.Response(429, headers={"Retry-After": "9"}, json={})
        return httpx.Response(404, json={"error": {"status": 404, "message": "not found"}})

    app = create_app(
        settings=_settings(tmp_path / "configured"),
        spotify_transport=httpx.MockTransport(handler),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        for endpoint, spotify_id in (
            ("/download/track", TRACK_ID_1),
            ("/download/playlist", PLAYLIST_ID),
            ("/download/album", ALBUM_ID),
        ):
            missing = await client.post(endpoint, json={"spotify_id": spotify_id})
            assert missing.status_code == 404
            assert missing.json()["code"] == "spotify_not_found"

        limited = await client.post("/download/track", json={"spotify_id": TRACK_ID_2})
        assert limited.status_code == 429
        assert limited.headers["retry-after"] == "9"
        assert limited.json()["code"] == "spotify_rate_limited"
        assert limited.json()["retry_after"] == 9
        assert app.state.job_repository.stored_job_count() == 0

    unconfigured_app = create_app(
        settings=_settings(tmp_path / "unconfigured", client_id="", client_secret=""),
    )
    async with (
        unconfigured_app.router.lifespan_context(unconfigured_app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=unconfigured_app),
            base_url="http://test",
        ) as client,
    ):
        res = await client.post("/download/track", json={"spotify_id": TRACK_ID_1})
        assert res.status_code == 503
        assert res.json()["code"] == "spotify_not_configured"


async def test_download_endpoints_reuse_sqlite_metadata_cache_without_repeat_spotify_calls(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.services.download_manager.download_track", _fake_download_track())
    api_calls: list[str] = []

    t1 = _make_spotify_track_json(TRACK_ID_1, name="Cached Song", artists=["Cached Artist"])
    t2 = _make_spotify_track_json(TRACK_ID_2, name="Cached Song 2", artists=["Cached Artist"])

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        api_calls.append(url)
        if url == f"https://api.spotify.com/v1/tracks/{TRACK_ID_1}":
            return httpx.Response(200, json=t1)
        if url == f"https://api.spotify.com/v1/playlists/{PLAYLIST_ID}":
            return httpx.Response(200, json=_make_playlist_json(PLAYLIST_ID, [t1, t2]))
        if url == f"https://api.spotify.com/v1/albums/{ALBUM_ID}":
            return httpx.Response(200, json=_make_album_json(ALBUM_ID, [t1, t2]))
        return httpx.Response(404)

    app = create_app(
        settings=_settings(tmp_path, max_active_jobs_per_ip=5),
        spotify_transport=httpx.MockTransport(handler),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        assert (await client.get(f"/track/{TRACK_ID_1}")).status_code == 200
        assert (await client.get(f"/playlist/{PLAYLIST_ID}")).status_code == 200
        assert (await client.get(f"/album/{ALBUM_ID}")).status_code == 200
        assert len(api_calls) == 3

        track_job = await client.post("/download/track", json={"spotify_id": TRACK_ID_1})
        playlist_job = await client.post(
            "/download/playlist",
            json={"spotify_id": PLAYLIST_ID, "track_ids": [TRACK_ID_2]},
        )
        album_job = await client.post(
            "/download/album",
            json={"spotify_id": ALBUM_ID, "track_ids": [TRACK_ID_1]},
        )
        assert track_job.status_code == 200
        assert playlist_job.status_code == 200
        assert album_job.status_code == 200

        # Zero extra Spotify API calls because SQLite metadata cache served all three lookups
        assert len(api_calls) == 3

        for res in (track_job, playlist_job, album_job):
            done = await _wait_for_terminal(client, res.json()["job_id"])
            assert done["status"] == "completed"
