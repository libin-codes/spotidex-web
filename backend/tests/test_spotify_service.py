import asyncio
import base64
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.config import Settings
from app.main import create_app
from app.services.cache import CacheStore, SQLiteCacheStore

VALID_TRACK_ID = "5ER4CebTR7M7JEV9XE5quI"
VALID_ALBUM_ID = "5GZWiluhlQ3tpn9gdIxpaT"
VALID_PLAYLIST_ID = "7DgPQwzEoUVfQYBiMLER9Z"


class FakeClock:
    def __init__(self, initial: float = 1_700_000_000.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _spotify_settings(tmp_path: Path, **overrides: object) -> Settings:
    base: dict[str, object] = {
        "client_id": "test-client-id",
        "client_secret": "test-client-secret",
        "temp_dir": tmp_path / "tmp",
        "cache_db_path": tmp_path / "cache" / "cache.sqlite3",
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)  # type: ignore[arg-type]


def _make_track_payload(
    track_id: str = VALID_TRACK_ID,
    *,
    name: str = "Effullmee",
    artists: list[str] | None = None,
    album_name: str = "Do Not Leave Baggage All the Way",
    album_artists: list[str] | None = None,
    release_date: str = "2004-06-15",
    duration_ms: int = 16_800,
    track_number: int | None = 3,
    cover_url: str = "https://i.scdn.co/image/cover-1",
    is_local: bool = False,
    item_type: str = "track",
) -> dict[str, Any]:
    track_artists = artists if artists is not None else ["Secret Dakota Ring"]
    parent_artists = album_artists if album_artists is not None else ["Secret Dakota Ring"]
    payload: dict[str, Any] = {
        "id": track_id,
        "type": item_type,
        "is_local": is_local,
        "name": name,
        "duration_ms": duration_ms,
        "artists": [{"name": a} for a in track_artists],
        "album": {
            "name": album_name,
            "release_date": release_date,
            "images": [{"url": cover_url}] if cover_url else [],
            "artists": [{"name": a} for a in parent_artists],
        },
    }
    if track_number is not None:
        payload["track_number"] = track_number
    return payload


async def test_get_track_authenticates_and_populates_track_number_and_album_artists(
    tmp_path: Path,
) -> None:
    seen_requests: list[tuple[str, str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(
            (request.method, str(request.url), request.headers.get("authorization"))
        )
        if str(request.url) == "https://accounts.spotify.com/api/token":
            expected_basic = base64.b64encode(b"test-client-id:test-client-secret").decode("ascii")
            assert request.headers.get("authorization") == f"Basic {expected_basic}"
            assert b"grant_type=client_credentials" in request.content
            return httpx.Response(
                200,
                json={"access_token": "token-abc", "token_type": "Bearer", "expires_in": 3600},
            )
        if str(request.url) == f"https://api.spotify.com/v1/tracks/{VALID_TRACK_ID}":
            assert request.headers.get("authorization") == "Bearer token-abc"
            return httpx.Response(
                200,
                json=_make_track_payload(
                    VALID_TRACK_ID,
                    artists=["Secret Dakota Ring", "Guest Vocalist"],
                    album_artists=["Secret Dakota Ring"],
                    track_number=7,
                ),
            )
        return httpx.Response(404, json={"error": {"status": 404, "message": "not found"}})

    app = create_app(
        settings=_spotify_settings(tmp_path),
        spotify_transport=httpx.MockTransport(handler),
        clock=FakeClock(),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        res = await client.get(f"/track/{VALID_TRACK_ID}")

    assert res.status_code == 200
    assert res.json() == {
        "spotify_id": VALID_TRACK_ID,
        "name": "Effullmee",
        "cover_url": "https://i.scdn.co/image/cover-1",
        "artists": ["Secret Dakota Ring", "Guest Vocalist"],
        "album_name": "Do Not Leave Baggage All the Way",
        "year": "2004",
        "duration_seconds": 16,
        "track_number": 7,
        "album_artists": ["Secret Dakota Ring"],
    }
    assert len(seen_requests) == 2


async def test_single_flight_oauth_token_refresh_on_cold_start_expiry_and_401(
    tmp_path: Path,
) -> None:
    clock = FakeClock()
    token_calls = 0
    revoked_tokens: set[str] = set()

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal token_calls
        if str(request.url) == "https://accounts.spotify.com/api/token":
            token_calls += 1
            current_num = token_calls
            # Yield control so concurrent callers pile up behind the token fetch
            await asyncio.sleep(0.02)
            return httpx.Response(
                200,
                json={
                    "access_token": f"tok-{current_num}",
                    "token_type": "Bearer",
                    "expires_in": 60,
                },
            )
        auth = request.headers.get("authorization", "")
        token = auth.removeprefix("Bearer ")
        if token in revoked_tokens:
            return httpx.Response(401, json={"error": {"status": 401, "message": "expired"}})
        track_id = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, json=_make_track_payload(track_id, name=f"Track {track_id}"))

    app = create_app(
        settings=_spotify_settings(tmp_path),
        spotify_transport=httpx.MockTransport(handler),
        clock=clock,
    )

    def _track_id(idx: int) -> str:
        return f"TrackId000000000000{idx:03d}"

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        # 1. Cold-start burst: 12 concurrent requests must perform only 1 token request
        cold_responses = await asyncio.gather(
            *[client.get(f"/track/{_track_id(i)}") for i in range(12)]
        )
        assert all(r.status_code == 200 for r in cold_responses)
        assert token_calls == 1

        # 2. Before expiry, reuse cached token (zero extra token calls)
        clock.advance(30.0)
        mid_res = await client.get(f"/track/{_track_id(99)}")
        assert mid_res.status_code == 200
        assert token_calls == 1

        # 3. Past expiry: 8 concurrent requests trigger exactly 1 refresh
        clock.advance(40.0)
        expiry_responses = await asyncio.gather(
            *[client.get(f"/track/{_track_id(20 + i)}") for i in range(8)]
        )
        assert all(r.status_code == 200 for r in expiry_responses)
        assert token_calls == 2

        # 4. Early token revocation (401): 6 concurrent requests trigger exactly 1 refresh
        revoked_tokens.add("tok-2")
        retry_responses = await asyncio.gather(
            *[client.get(f"/track/{_track_id(40 + i)}") for i in range(6)]
        )
        assert all(r.status_code == 200 for r in retry_responses)
        assert token_calls == 3


async def test_get_playlist_paginates_and_filters_null_local_and_non_track_items(
    tmp_path: Path,
) -> None:
    page2_url = f"https://api.spotify.com/v1/playlists/{VALID_PLAYLIST_ID}/tracks?offset=2&limit=2"

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if url == f"https://api.spotify.com/v1/playlists/{VALID_PLAYLIST_ID}":
            return httpx.Response(
                200,
                json={
                    "id": VALID_PLAYLIST_ID,
                    "name": "Roadtrip Mix",
                    "images": [{"url": "https://i.scdn.co/image/pl-cover"}],
                    "owner": {"display_name": "DJ Test"},
                    "tracks": {
                        "total": 99,  # Deliberately inflated / includes filtered items
                        "next": page2_url,
                        "items": [
                            {
                                "track": _make_track_payload(
                                    "Track00000000000000001", name="Song 1", duration_ms=100_000
                                )
                            },
                            None,
                            {
                                "is_local": True,
                                "track": _make_track_payload(
                                    "Local00000000000000001", name="Local MP3", is_local=True
                                ),
                            },
                            {"track": None},
                            {
                                "track": _make_track_payload(
                                    "Episode000000000000001",
                                    name="Podcast Ep 1",
                                    duration_ms=1_800_000,
                                    item_type="episode",
                                )
                            },
                        ],
                    },
                },
            )
        if url == page2_url:
            return httpx.Response(
                200,
                json={
                    "next": None,
                    "items": [
                        {"track": _make_track_payload("", name="No ID Track", duration_ms=90_000)},
                        {
                            "track": _make_track_payload(
                                "Track00000000000000002", name="Song 2", duration_ms=150_000
                            )
                        },
                        {
                            "track": _make_track_payload(
                                "Track00000000000000003", name="Song 3", duration_ms=50_000
                            )
                        },
                    ],
                },
            )
        return httpx.Response(404)

    app = create_app(
        settings=_spotify_settings(tmp_path),
        spotify_transport=httpx.MockTransport(handler),
        clock=FakeClock(),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        res = await client.get(f"/playlist/{VALID_PLAYLIST_ID}")

    assert res.status_code == 200
    body = res.json()
    assert body["spotify_id"] == VALID_PLAYLIST_ID
    assert body["name"] == "Roadtrip Mix"
    assert body["creator"] == "DJ Test"
    assert body["cover_url"] == "https://i.scdn.co/image/pl-cover"
    assert [t["spotify_id"] for t in body["tracks"]] == [
        "Track00000000000000001",
        "Track00000000000000002",
        "Track00000000000000003",
    ]
    assert body["length"] == 3
    assert body["duration_seconds"] == 300


async def test_get_playlist_supports_2026_items_schema_and_respects_browse_cap(
    tmp_path: Path,
) -> None:
    fetched_urls: list[str] = []
    page2_url = f"https://api.spotify.com/v1/playlists/{VALID_PLAYLIST_ID}/items?offset=3&limit=3"
    page3_url = f"https://api.spotify.com/v1/playlists/{VALID_PLAYLIST_ID}/items?offset=6&limit=3"

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        fetched_urls.append(url)
        if url == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if url == f"https://api.spotify.com/v1/playlists/{VALID_PLAYLIST_ID}":
            return httpx.Response(
                200,
                json={
                    "id": VALID_PLAYLIST_ID,
                    "name": "2026 Schema Playlist",
                    "images": [],
                    "owner": {"id": "owner-handle"},
                    "items": {
                        "total": 9,
                        "next": page2_url,
                        "items": [
                            {
                                "item": _make_track_payload(
                                    f"Pl2026Track000000000{i:02d}", name=f"T{i}", duration_ms=60_000
                                )
                            }
                            for i in range(1, 4)
                        ],
                    },
                },
            )
        if url == page2_url:
            return httpx.Response(
                200,
                json={
                    "next": page3_url,
                    "items": [
                        {
                            "item": _make_track_payload(
                                f"Pl2026Track000000000{i:02d}", name=f"T{i}", duration_ms=60_000
                            )
                        }
                        for i in range(4, 7)
                    ],
                },
            )
        if url == page3_url:
            return httpx.Response(
                200,
                json={
                    "next": None,
                    "items": [
                        {
                            "item": _make_track_payload(
                                f"Pl2026Track000000000{i:02d}", name=f"T{i}", duration_ms=60_000
                            )
                        }
                        for i in range(7, 10)
                    ],
                },
            )
        return httpx.Response(404)

    app = create_app(
        settings=_spotify_settings(tmp_path, max_collection_browse_tracks=5),
        spotify_transport=httpx.MockTransport(handler),
        clock=FakeClock(),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        res = await client.get(f"/playlist/{VALID_PLAYLIST_ID}")

    assert res.status_code == 200
    body = res.json()
    assert body["creator"] == "owner-handle"
    assert body["length"] == 5
    assert len(body["tracks"]) == 5
    assert body["duration_seconds"] == 300
    assert [t["name"] for t in body["tracks"]] == ["T1", "T2", "T3", "T4", "T5"]
    # Must stop before fetching page 3 once browse cap (5) is reached
    assert page3_url not in fetched_urls


async def test_get_album_paginates_beyond_50_populates_album_fields_and_caps_results(
    tmp_path: Path,
) -> None:
    page2_url = f"https://api.spotify.com/v1/albums/{VALID_ALBUM_ID}/tracks?offset=50&limit=50"

    def _simplified_track(idx: int) -> dict[str, Any]:
        return {
            "id": f"AlbumTrk00000000000{idx:03d}",
            "type": "track",
            "is_local": False,
            "name": f"Track {idx}",
            "duration_ms": 100_000,
            "track_number": idx,
            "artists": [{"name": f"Featured {idx}"}],
        }

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if url == f"https://api.spotify.com/v1/albums/{VALID_ALBUM_ID}":
            return httpx.Response(
                200,
                json={
                    "id": VALID_ALBUM_ID,
                    "name": "Deluxe Anthology",
                    "release_date": "2019-11-01",
                    "images": [{"url": "https://i.scdn.co/image/album-cover"}],
                    "artists": [{"name": "Primary Band"}],
                    "tracks": {
                        "total": 62,
                        "next": page2_url,
                        "items": [_simplified_track(i) for i in range(1, 51)],
                    },
                },
            )
        if url == page2_url:
            return httpx.Response(
                200,
                json={
                    "next": None,
                    "items": [
                        None,
                        {"id": "", "type": "track", "name": "Missing ID", "duration_ms": 50_000},
                        {
                            "id": "LocalAlb00000000000001",
                            "type": "track",
                            "is_local": True,
                            "name": "Local",
                        },
                        *[_simplified_track(i) for i in range(51, 61)],
                    ],
                },
            )
        return httpx.Response(404)

    app = create_app(
        settings=_spotify_settings(tmp_path, max_collection_browse_tracks=55),
        spotify_transport=httpx.MockTransport(handler),
        clock=FakeClock(),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        res = await client.get(f"/album/{VALID_ALBUM_ID}")

    assert res.status_code == 200
    body = res.json()
    assert body["spotify_id"] == VALID_ALBUM_ID
    assert body["name"] == "Deluxe Anthology"
    assert body["artists"] == ["Primary Band"]
    assert body["length"] == 55
    assert len(body["tracks"]) == 55
    assert body["duration_seconds"] == 55 * 100

    first_track = body["tracks"][0]
    assert first_track["track_number"] == 1
    assert first_track["album_artists"] == ["Primary Band"]
    assert first_track["album_name"] == "Deluxe Anthology"
    assert first_track["year"] == "2019"
    assert first_track["cover_url"] == "https://i.scdn.co/image/album-cover"

    last_track = body["tracks"][-1]
    assert last_track["track_number"] == 55


async def test_get_album_handles_empty_album_cleanly(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if url == f"https://api.spotify.com/v1/albums/{VALID_ALBUM_ID}":
            return httpx.Response(
                200,
                json={
                    "id": VALID_ALBUM_ID,
                    "name": "Empty Release",
                    "release_date": "2024",
                    "images": [],
                    "artists": [{"name": "Solo Artist"}],
                    "tracks": {"total": 0, "next": None, "items": []},
                },
            )
        return httpx.Response(404)

    app = create_app(
        settings=_spotify_settings(tmp_path),
        spotify_transport=httpx.MockTransport(handler),
        clock=FakeClock(),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        res = await client.get(f"/album/{VALID_ALBUM_ID}")

    assert res.status_code == 200
    assert res.json() == {
        "spotify_id": VALID_ALBUM_ID,
        "name": "Empty Release",
        "cover_url": "",
        "artists": ["Solo Artist"],
        "length": 0,
        "tracks": [],
        "duration_seconds": 0,
    }


async def test_search_and_search_tracks_parse_results_and_support_long_queries(
    tmp_path: Path,
) -> None:
    long_query = "Secret Dakota Ring Do Not Leave Baggage All The Way"
    assert len(long_query) > 30

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if request.url.path == "/v1/search":
            search_type = request.url.params.get("type")
            assert request.url.params.get("q") == long_query
            if search_type == "track":
                return httpx.Response(
                    200,
                    json={
                        "tracks": {
                            "items": [
                                None,
                                _make_track_payload(VALID_TRACK_ID, track_number=2),
                                _make_track_payload("Local00000000000000001", is_local=True),
                            ]
                        }
                    },
                )
            if search_type == "track,playlist,album":
                return httpx.Response(
                    200,
                    json={
                        "tracks": {
                            "items": [None, _make_track_payload(VALID_TRACK_ID, track_number=4)]
                        },
                        "playlists": {
                            "items": [
                                None,
                                {
                                    "id": VALID_PLAYLIST_ID,
                                    "name": "Indie Classics",
                                    "images": [{"url": "https://i.scdn.co/image/pl1"}],
                                    "owner": {"display_name": "Curator"},
                                    "items": {"total": 42},
                                },
                                {
                                    "id": "PlaylistLegacy00000001",
                                    "name": "Legacy Schema Playlist",
                                    "images": [],
                                    "owner": {"id": "legacy-user"},
                                    "tracks": {"total": 18},
                                },
                            ]
                        },
                        "albums": {
                            "items": [
                                None,
                                {
                                    "id": VALID_ALBUM_ID,
                                    "name": "Do Not Leave Baggage All the Way",
                                    "images": [{"url": "https://i.scdn.co/image/alb1"}],
                                    "artists": [{"name": "Secret Dakota Ring"}],
                                    "total_tracks": 13,
                                },
                            ]
                        },
                    },
                )
        return httpx.Response(404)

    app = create_app(
        settings=_spotify_settings(tmp_path),
        spotify_transport=httpx.MockTransport(handler),
        clock=FakeClock(),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        all_res = await client.get("/search", params={"query": f"  {long_query}  "})
        tracks_res = await client.get("/search/tracks", params={"query": long_query})

    assert all_res.status_code == 200
    all_body = all_res.json()
    assert len(all_body["tracks"]) == 1
    assert all_body["tracks"][0]["track_number"] == 4
    assert all_body["playlists"] == [
        {
            "spotify_id": VALID_PLAYLIST_ID,
            "name": "Indie Classics",
            "cover_url": "https://i.scdn.co/image/pl1",
            "creator": "Curator",
            "total_tracks": 42,
        },
        {
            "spotify_id": "PlaylistLegacy00000001",
            "name": "Legacy Schema Playlist",
            "cover_url": "",
            "creator": "legacy-user",
            "total_tracks": 18,
        },
    ]
    assert all_body["albums"] == [
        {
            "spotify_id": VALID_ALBUM_ID,
            "name": "Do Not Leave Baggage All the Way",
            "cover_url": "https://i.scdn.co/image/alb1",
            "artists": ["Secret Dakota Ring"],
            "total_tracks": 13,
        }
    ]

    assert tracks_res.status_code == 200
    tracks_body = tracks_res.json()
    assert len(tracks_body) == 1
    assert tracks_body[0]["spotify_id"] == VALID_TRACK_ID
    assert tracks_body[0]["track_number"] == 2


@pytest.mark.parametrize(
    ("endpoint", "bad_id"),
    [
        ("/track", "short"),
        ("/track", "5ER4CebTR7M7JEV9XE5qu!"),
        ("/track", "5ER4CebTR7M7JEV9XE5quI999"),
        ("/playlist", "not-a-valid-id"),
        ("/album", "bad_id_with_underscore"),
    ],
)
async def test_invalid_spotify_ids_return_structured_400_without_upstream_calls(
    tmp_path: Path,
    endpoint: str,
    bad_id: str,
) -> None:
    upstream_calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal upstream_calls
        upstream_calls += 1
        return httpx.Response(200, json={})

    app = create_app(
        settings=_spotify_settings(tmp_path),
        spotify_transport=httpx.MockTransport(handler),
        clock=FakeClock(),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        res = await client.get(f"{endpoint}/{bad_id}")

    assert res.status_code == 400
    body = res.json()
    assert body["code"] == "invalid_spotify_id"
    assert isinstance(body["detail"], str) and body["detail"]
    assert upstream_calls == 0


async def test_malformed_search_queries_return_structured_400_or_422_without_upstream_calls(
    tmp_path: Path,
) -> None:
    upstream_calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal upstream_calls
        upstream_calls += 1
        return httpx.Response(200, json={})

    app = create_app(
        settings=_spotify_settings(tmp_path),
        spotify_transport=httpx.MockTransport(handler),
        clock=FakeClock(),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        missing_res = await client.get("/search")
        blank_res = await client.get("/search", params={"query": "   "})
        blank_tracks_res = await client.get("/search/tracks", params={"query": ""})
        ctrl_res = await client.get("/search", params={"query": "hello\x00world"})
        too_long_res = await client.get("/search", params={"query": "a" * 201})

    assert missing_res.status_code == 422
    assert missing_res.json()["code"] == "validation_error"

    for res in (blank_res, blank_tracks_res, ctrl_res, too_long_res):
        assert res.status_code == 400
        body = res.json()
        assert body["code"] == "invalid_search_query"
        assert isinstance(body["detail"], str) and body["detail"]

    assert upstream_calls == 0


async def test_missing_spotify_resources_return_structured_404(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        return httpx.Response(404, json={"error": {"status": 404, "message": "Non existing id"}})

    app = create_app(
        settings=_spotify_settings(tmp_path),
        spotify_transport=httpx.MockTransport(handler),
        clock=FakeClock(),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        track_res = await client.get(f"/track/{VALID_TRACK_ID}")
        playlist_res = await client.get(f"/playlist/{VALID_PLAYLIST_ID}")
        album_res = await client.get(f"/album/{VALID_ALBUM_ID}")

    for res in (track_res, playlist_res, album_res):
        assert res.status_code == 404
        body = res.json()
        assert body["code"] == "spotify_not_found"
        assert "not found" in body["detail"].lower()


@pytest.mark.parametrize(
    ("retry_header", "expected_retry"),
    [
        ("17", 17),
        ("2.4", 3),
        (None, 5),
    ],
)
async def test_spotify_429_propagates_retry_after_header_and_body(
    tmp_path: Path,
    retry_header: str | None,
    expected_retry: int,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        headers = {"Retry-After": retry_header} if retry_header is not None else {}
        return httpx.Response(429, headers=headers, json={"error": {"status": 429}})

    app = create_app(
        settings=_spotify_settings(tmp_path),
        spotify_transport=httpx.MockTransport(handler),
        clock=FakeClock(),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        res = await client.get(f"/track/{VALID_TRACK_ID}")

    assert res.status_code == 429
    assert res.headers["retry-after"] == str(expected_retry)
    body = res.json()
    assert body["code"] == "spotify_rate_limited"
    assert body["retry_after"] == expected_retry


@pytest.mark.parametrize(
    ("outcome", "expected_status", "expected_code"),
    [
        ("spotify_400", 400, "spotify_bad_request"),
        ("spotify_403", 502, "spotify_forbidden"),
        ("spotify_500", 502, "spotify_upstream_error"),
        ("spotify_502", 502, "spotify_upstream_error"),
        ("invalid_json", 502, "spotify_invalid_response"),
        ("persistent_401", 502, "spotify_auth_error"),
        ("spotify_503", 503, "spotify_unavailable"),
        ("connect_error", 503, "spotify_unreachable"),
        ("spotify_504", 504, "spotify_timeout"),
        ("read_timeout", 504, "spotify_timeout"),
        ("token_timeout", 504, "spotify_timeout"),
        ("token_connect_error", 503, "spotify_unreachable"),
        ("token_429", 429, "spotify_rate_limited"),
    ],
)
async def test_upstream_errors_and_timeouts_map_cleanly_instead_of_500(
    tmp_path: Path,
    outcome: str,
    expected_status: int,
    expected_code: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://accounts.spotify.com/api/token":
            if outcome == "token_timeout":
                raise httpx.ReadTimeout("token timed out", request=request)
            if outcome == "token_connect_error":
                raise httpx.ConnectError("dns failure", request=request)
            if outcome == "token_429":
                return httpx.Response(429, headers={"Retry-After": "9"})
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})

        if outcome == "spotify_400":
            return httpx.Response(400, json={"error": {"status": 400}})
        if outcome == "spotify_403":
            return httpx.Response(403, json={"error": {"status": 403}})
        if outcome == "spotify_500":
            return httpx.Response(500, json={"error": {"status": 500}})
        if outcome == "spotify_502":
            return httpx.Response(502, text="Bad Gateway")
        if outcome == "invalid_json":
            return httpx.Response(200, text="<html>not json</html>")
        if outcome == "persistent_401":
            return httpx.Response(401, json={"error": {"status": 401}})
        if outcome == "spotify_503":
            return httpx.Response(503, headers={"Retry-After": "12"})
        if outcome == "connect_error":
            raise httpx.ConnectError("connection reset", request=request)
        if outcome == "spotify_504":
            return httpx.Response(504, text="Gateway Timeout")
        if outcome == "read_timeout":
            raise httpx.ReadTimeout("upstream timed out", request=request)
        return httpx.Response(200, json=_make_track_payload(VALID_TRACK_ID))

    app = create_app(
        settings=_spotify_settings(tmp_path),
        spotify_transport=httpx.MockTransport(handler),
        clock=FakeClock(),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        res = await client.get(f"/track/{VALID_TRACK_ID}")

    assert res.status_code == expected_status
    body = res.json()
    assert body["code"] == expected_code
    if outcome == "spotify_503":
        assert res.headers["retry-after"] == "12"
        assert body["retry_after"] == 12
    if outcome == "token_429":
        assert res.headers["retry-after"] == "9"
        assert body["retry_after"] == 9


async def test_pagination_ignores_untrusted_next_url_host(tmp_path: Path) -> None:
    requested_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requested_urls.append(url)
        if url == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if url == f"https://api.spotify.com/v1/playlists/{VALID_PLAYLIST_ID}":
            return httpx.Response(
                200,
                json={
                    "id": VALID_PLAYLIST_ID,
                    "name": "Untrusted Next",
                    "images": [],
                    "owner": {"display_name": "Tester"},
                    "tracks": {
                        "next": "http://169.254.169.254/latest/meta-data/",
                        "items": [{"track": _make_track_payload(VALID_TRACK_ID)}],
                    },
                },
            )
        return httpx.Response(500)

    app = create_app(
        settings=_spotify_settings(tmp_path),
        spotify_transport=httpx.MockTransport(handler),
        clock=FakeClock(),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        res = await client.get(f"/playlist/{VALID_PLAYLIST_ID}")

    assert res.status_code == 200
    assert res.json()["length"] == 1
    assert not any("169.254.169.254" in u for u in requested_urls)


async def test_spotify_metadata_uses_sqlite_cache_with_per_type_ttls_and_persists_across_restarts(
    tmp_path: Path,
) -> None:
    clock = FakeClock()
    api_calls: dict[str, int] = {"track": 0, "playlist": 0, "album": 0, "search": 0}
    version = 1

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 36000})
        path = request.url.path
        if path == f"/v1/tracks/{VALID_TRACK_ID}":
            api_calls["track"] += 1
            return httpx.Response(
                200,
                json=_make_track_payload(VALID_TRACK_ID, name=f"Track v{version}"),
            )
        if path == f"/v1/playlists/{VALID_PLAYLIST_ID}":
            api_calls["playlist"] += 1
            return httpx.Response(
                200,
                json={
                    "id": VALID_PLAYLIST_ID,
                    "name": f"Playlist v{version}",
                    "images": [],
                    "owner": {"display_name": "Tester"},
                    "tracks": {
                        "total": 1,
                        "next": None,
                        "items": [{"track": _make_track_payload(VALID_TRACK_ID)}],
                    },
                },
            )
        if path == f"/v1/albums/{VALID_ALBUM_ID}":
            api_calls["album"] += 1
            return httpx.Response(
                200,
                json={
                    "id": VALID_ALBUM_ID,
                    "name": f"Album v{version}",
                    "release_date": "2020",
                    "images": [],
                    "artists": [{"name": "Artist"}],
                    "tracks": {
                        "total": 1,
                        "next": None,
                        "items": [
                            {
                                "id": VALID_TRACK_ID,
                                "type": "track",
                                "name": "Track 1",
                                "duration_ms": 120_000,
                                "track_number": 1,
                                "artists": [{"name": "Artist"}],
                            }
                        ],
                    },
                },
            )
        if path == "/v1/search":
            api_calls["search"] += 1
            return httpx.Response(
                200,
                json={
                    "tracks": {
                        "items": [
                            _make_track_payload(VALID_TRACK_ID, name=f"Search Track v{version}")
                        ]
                    },
                    "playlists": {"items": []},
                    "albums": {"items": []},
                },
            )
        return httpx.Response(404)

    settings = _spotify_settings(
        tmp_path,
        cache_search_ttl_seconds=60,
        cache_collection_ttl_seconds=300,
        cache_track_ttl_seconds=900,
    )

    # First app instance populates SQLite WAL cache
    app1 = create_app(
        settings=settings,
        spotify_transport=httpx.MockTransport(handler),
        clock=clock,
    )
    async with (
        app1.router.lifespan_context(app1),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app1),
            base_url="http://test",
        ) as client,
    ):
        assert (await client.get(f"/track/{VALID_TRACK_ID}")).json()["name"] == "Track v1"
        assert (await client.get(f"/playlist/{VALID_PLAYLIST_ID}")).json()["name"] == "Playlist v1"
        assert (await client.get(f"/album/{VALID_ALBUM_ID}")).json()["name"] == "Album v1"
        assert (await client.get("/search", params={"query": "Effullmee"})).json()["tracks"][0][
            "name"
        ] == "Search Track v1"
        assert (await client.get("/search/tracks", params={"query": "Effullmee"})).json()[0][
            "name"
        ] == "Search Track v1"
        assert api_calls == {"track": 1, "playlist": 1, "album": 1, "search": 2}

        # Second identical requests (and case-folded search) must be pure cache hits
        assert (await client.get(f"/track/{VALID_TRACK_ID}")).json()["name"] == "Track v1"
        assert (await client.get(f"/playlist/{VALID_PLAYLIST_ID}")).json()["name"] == "Playlist v1"
        assert (await client.get(f"/album/{VALID_ALBUM_ID}")).json()["name"] == "Album v1"
        assert (await client.get("/search", params={"query": "  effullmee  "})).json()["tracks"][0][
            "name"
        ] == "Search Track v1"
        assert (await client.get("/search/tracks", params={"query": "EFFULLMEE"})).json()[0][
            "name"
        ] == "Search Track v1"
        assert api_calls == {"track": 1, "playlist": 1, "album": 1, "search": 2}

    # Restart app with same cache_db_path: cached entries persist with zero upstream calls
    def fail_if_called(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Unexpected upstream call after restart: {request.url}")

    app2 = create_app(
        settings=settings,
        spotify_transport=httpx.MockTransport(fail_if_called),
        clock=clock,
    )
    async with (
        app2.router.lifespan_context(app2),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app2),
            base_url="http://test",
        ) as client,
    ):
        assert (await client.get(f"/track/{VALID_TRACK_ID}")).json()["name"] == "Track v1"
        assert (await client.get(f"/playlist/{VALID_PLAYLIST_ID}")).json()["name"] == "Playlist v1"
        assert (await client.get(f"/album/{VALID_ALBUM_ID}")).json()["name"] == "Album v1"
        assert (await client.get("/search", params={"query": "effullmee"})).json()["tracks"][0][
            "name"
        ] == "Search Track v1"

    # Third app instance verifies staged TTL expiry (search -> collection -> track)
    version = 2
    app3 = create_app(
        settings=settings,
        spotify_transport=httpx.MockTransport(handler),
        clock=clock,
    )
    async with (
        app3.router.lifespan_context(app3),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app3),
            base_url="http://test",
        ) as client,
    ):
        # Advance past search TTL (60s), before collection TTL (300s)
        clock.advance(65.0)
        assert (await client.get("/search", params={"query": "effullmee"})).json()["tracks"][0][
            "name"
        ] == "Search Track v2"
        assert (await client.get(f"/playlist/{VALID_PLAYLIST_ID}")).json()["name"] == "Playlist v1"
        assert (await client.get(f"/track/{VALID_TRACK_ID}")).json()["name"] == "Track v1"

        # Advance past collection TTL (300s total), before track TTL (900s)
        clock.advance(250.0)
        assert (await client.get(f"/playlist/{VALID_PLAYLIST_ID}")).json()["name"] == "Playlist v2"
        assert (await client.get(f"/album/{VALID_ALBUM_ID}")).json()["name"] == "Album v2"
        assert (await client.get(f"/track/{VALID_TRACK_ID}")).json()["name"] == "Track v1"

        # Advance past track TTL (900s total)
        clock.advance(600.0)
        assert (await client.get(f"/track/{VALID_TRACK_ID}")).json()["name"] == "Track v2"


async def test_corrupt_cache_entry_degrades_gracefully_and_refetches(tmp_path: Path) -> None:
    clock = FakeClock()
    store = SQLiteCacheStore(db_path=tmp_path / "corrupt.sqlite3", clock=clock)
    await store.set(f"spotify:track:v1:{VALID_TRACK_ID}", "{not valid json", ttl_seconds=600)

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if request.url.path == f"/v1/tracks/{VALID_TRACK_ID}":
            return httpx.Response(200, json=_make_track_payload(VALID_TRACK_ID, name="Recovered"))
        return httpx.Response(404)

    app = create_app(
        settings=_spotify_settings(tmp_path),
        spotify_transport=httpx.MockTransport(handler),
        cache_store=store,
        clock=clock,
    )
    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
            ) as client,
        ):
            res = await client.get(f"/track/{VALID_TRACK_ID}")
            assert res.status_code == 200
            assert res.json()["name"] == "Recovered"
    finally:
        await store.close()


async def test_spotify_429_parses_http_date_retry_after_header(tmp_path: Path) -> None:
    future_date = format_datetime(datetime.now(UTC) + timedelta(seconds=30), usegmt=True)

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        return httpx.Response(429, headers={"Retry-After": future_date})

    app = create_app(
        settings=_spotify_settings(tmp_path),
        spotify_transport=httpx.MockTransport(handler),
        clock=FakeClock(),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        res = await client.get(f"/track/{VALID_TRACK_ID}")

    assert res.status_code == 429
    retry_after = res.json()["retry_after"]
    assert 20 <= retry_after <= 35
    assert res.headers["retry-after"] == str(retry_after)


async def test_unwritable_cache_path_degrades_gracefully_without_breaking_lookups(
    tmp_path: Path,
) -> None:
    blocker = tmp_path / "occupied-file"
    blocker.write_text("cannot be a directory")

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        if request.url.path == f"/v1/tracks/{VALID_TRACK_ID}":
            return httpx.Response(200, json=_make_track_payload(VALID_TRACK_ID, name="No Cache OK"))
        return httpx.Response(404)

    app = create_app(
        settings=_spotify_settings(tmp_path, cache_db_path=blocker / "cache.sqlite3"),
        spotify_transport=httpx.MockTransport(handler),
        clock=FakeClock(),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        res = await client.get(f"/track/{VALID_TRACK_ID}")
        assert res.status_code == 200
        assert res.json()["name"] == "No Cache OK"


async def test_swappable_custom_cache_store_protocol_works_without_sqlite(tmp_path: Path) -> None:
    class InMemoryCacheStore:
        def __init__(self) -> None:
            self.data: dict[str, str] = {}

        async def get(self, key: str) -> str | None:
            return self.data.get(key)

        async def set(self, key: str, value: str, ttl_seconds: int) -> None:
            if ttl_seconds > 0:
                self.data[key] = value

        async def delete(self, key: str) -> None:
            self.data.pop(key, None)

        async def close(self) -> None:
            return None

    custom_cache = InMemoryCacheStore()
    assert isinstance(custom_cache, CacheStore)
    track_fetches = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal track_fetches
        if str(request.url) == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        track_fetches += 1
        return httpx.Response(
            200, json=_make_track_payload(VALID_TRACK_ID, name="From Custom Cache")
        )

    app = create_app(
        settings=_spotify_settings(tmp_path),
        spotify_transport=httpx.MockTransport(handler),
        cache_store=custom_cache,
        clock=FakeClock(),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        r1 = await client.get(f"/track/{VALID_TRACK_ID}")
        r2 = await client.get(f"/track/{VALID_TRACK_ID}")

    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r2.json()["name"] == "From Custom Cache"
    assert track_fetches == 1
    assert not (tmp_path / "cache" / "cache.sqlite3").exists()


async def test_slow_spotify_request_does_not_block_concurrent_health_checks(
    tmp_path: Path,
) -> None:
    spotify_started = asyncio.Event()
    release_spotify = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        spotify_started.set()
        await release_spotify.wait()
        return httpx.Response(200, json=_make_track_payload(VALID_TRACK_ID))

    app = create_app(
        settings=_spotify_settings(tmp_path),
        spotify_transport=httpx.MockTransport(handler),
        clock=FakeClock(),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client,
    ):
        slow_task = asyncio.create_task(client.get(f"/track/{VALID_TRACK_ID}"))
        await asyncio.wait_for(spotify_started.wait(), timeout=2.0)

        # While Spotify request is suspended waiting on upstream IO, /health responds immediately
        health_res = await asyncio.wait_for(client.get("/health"), timeout=1.0)
        assert health_res.status_code == 200
        assert not slow_task.done()

        release_spotify.set()
        track_res = await asyncio.wait_for(slow_task, timeout=2.0)
        assert track_res.status_code == 200
