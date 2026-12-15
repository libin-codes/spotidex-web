from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from starlette.requests import HTTPConnection

from app.config import Settings
from app.main import create_app
from app.models import AlbumModel, PlaylistModel, TrackModel
from app.security import extract_client_ip
from app.services.downloader import _sanitize_filename_part
from app.services.health import DiskUsageProbe, ReadinessProbes
from app.services.rate_limiter import (
    InMemorySlidingWindowRateLimiter,
    RateLimitDecision,
    RateLimiter,
)
from tests.conftest import make_mock_spotify_transport


class _ManualClock:
    def __init__(self, initial: float = 1000.0) -> None:
        self._now = initial

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


def _offline_settings(tmp_path: Path, **overrides: object) -> Settings:
    base: dict[str, object] = {
        "client_id": "test-client-id",
        "client_secret": "test-client-secret",
        "temp_dir": tmp_path / "tmp",
        "cache_db_path": tmp_path / "cache" / "cache.sqlite3",
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)  # type: ignore[arg-type]


def _make_track(index: int = 1, name: str | None = None) -> TrackModel:
    return TrackModel(
        spotify_id=f"AbuseTrack{index:012d}",
        name=name if name is not None else f"Abuse Track {index}",
        cover_url="",
        artists=["Test Artist"],
        album_name="Test Album",
        year="2026",
        duration_seconds=180,
    )


def _make_playlist(index: int, tracks: list[TrackModel]) -> PlaylistModel:
    return PlaylistModel(
        spotify_id=f"AbuseList{index:013d}",
        name=f"Abuse Playlist {index}",
        cover_url="",
        creator="Tester",
        length=len(tracks),
        tracks=tracks,
        duration_seconds=sum(t.duration_seconds for t in tracks),
    )


def _make_album(index: int, tracks: list[TrackModel]) -> AlbumModel:
    return AlbumModel(
        spotify_id=f"AbuseAlbm{index:013d}",
        name=f"Abuse Album {index}",
        cover_url="",
        artists=["Test Artist"],
        length=len(tracks),
        tracks=tracks,
        duration_seconds=sum(t.duration_seconds for t in tracks),
    )


def _instant_fake_download(
    track: TrackModel,
    output_dir: str,
    on_progress: Callable[[float], None],
) -> None:
    on_progress(97.0)
    safe_name = _sanitize_filename_part(track.name) or "track"
    safe_artist = _sanitize_filename_part(track.artists[0]) if track.artists else ""
    stem = f"{safe_name} - {safe_artist}" if safe_artist else safe_name
    (Path(output_dir) / f"{stem}.mp3").write_bytes(b"ID3" + b"\x00" * 512)


def _make_connection(
    *,
    client: tuple[str, int] | None = ("198.51.100.10", 54321),
    headers: list[tuple[bytes, bytes]] | None = None,
) -> HTTPConnection:
    return HTTPConnection(
        {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/search",
            "raw_path": b"/search",
            "query_string": b"",
            "headers": headers or [],
            "client": client,
            "server": ("test", 80),
        }
    )


def test_extract_client_ip_ignores_xff_when_trusted_proxy_hops_is_zero() -> None:
    conn = _make_connection(
        client=("198.51.100.10", 12345),
        headers=[(b"x-forwarded-for", b"203.0.113.99, 192.0.2.5")],
    )
    assert extract_client_ip(conn, trusted_proxy_hops=0) == "198.51.100.10"


def test_extract_client_ip_peels_exact_trusted_hops_right_to_left_preventing_spoofing() -> None:
    # Single trusted proxy (N=1): rightmost XFF entry is the real client added by the proxy
    conn_one_hop = _make_connection(
        client=("10.0.0.1", 443),
        headers=[(b"x-forwarded-for", b"1.2.3.4, 5.6.7.8, 203.0.113.5")],
    )
    assert extract_client_ip(conn_one_hop, trusted_proxy_hops=1) == "203.0.113.5"

    # Two trusted proxies (N=2): peel proxy 1 + proxy 2 from right to land on real client
    conn_two_hops = _make_connection(
        client=("10.0.0.2", 443),
        headers=[(b"x-forwarded-for", b"9.9.9.9, 203.0.113.5, 172.68.0.1")],
    )
    assert extract_client_ip(conn_two_hops, trusted_proxy_hops=2) == "203.0.113.5"

    # Multiple X-Forwarded-For header lines are combined in wire order per RFC 9110
    conn_multi_header = _make_connection(
        client=("10.0.0.1", 443),
        headers=[
            (b"x-forwarded-for", b"1.1.1.1, 2.2.2.2"),
            (b"x-forwarded-for", b"203.0.113.42"),
        ],
    )
    assert extract_client_ip(conn_multi_header, trusted_proxy_hops=1) == "203.0.113.42"
    assert extract_client_ip(conn_multi_header, trusted_proxy_hops=2) == "2.2.2.2"


def test_extract_client_ip_handles_short_malformed_and_canonicalized_ips_safely() -> None:
    # Missing XFF falls back to peer address
    no_xff = _make_connection(client=("10.0.0.1", 443))
    assert extract_client_ip(no_xff, trusted_proxy_hops=1) == "10.0.0.1"

    # Chain shorter than trusted_proxy_hops falls back safely to peer address
    short_chain = _make_connection(
        client=("10.0.0.2", 443),
        headers=[(b"x-forwarded-for", b"203.0.113.5")],
    )
    assert extract_client_ip(short_chain, trusted_proxy_hops=2) == "10.0.0.2"

    # Malformed target XFF entry falls back safely to peer address
    malformed = _make_connection(
        client=("10.0.0.1", 443),
        headers=[(b"x-forwarded-for", b"203.0.113.5, not-an-ip")],
    )
    assert extract_client_ip(malformed, trusted_proxy_hops=1) == "10.0.0.1"

    # IPv6 canonicalization & IPv4-mapped IPv6 collapse prevent representation bypasses
    ipv6_unnormalized = _make_connection(
        client=("10.0.0.1", 443),
        headers=[(b"x-forwarded-for", b"2001:0db8:0000:0000::0001")],
    )
    assert extract_client_ip(ipv6_unnormalized, trusted_proxy_hops=1) == "2001:db8::1"

    ipv4_mapped = _make_connection(
        client=("10.0.0.1", 443),
        headers=[(b"x-forwarded-for", b"::ffff:203.0.113.7")],
    )
    assert extract_client_ip(ipv4_mapped, trusted_proxy_hops=1) == "203.0.113.7"

    # Optional port on IPv4 or bracketed IPv6 from proxies is stripped cleanly
    ipv4_with_port = _make_connection(
        client=("10.0.0.1", 443),
        headers=[(b"x-forwarded-for", b"203.0.113.8:54321")],
    )
    assert extract_client_ip(ipv4_with_port, trusted_proxy_hops=1) == "203.0.113.8"

    ipv6_with_port = _make_connection(
        client=("10.0.0.1", 443),
        headers=[(b"x-forwarded-for", b"[2001:0db8::1]:54321")],
    )
    assert extract_client_ip(ipv6_with_port, trusted_proxy_hops=1) == "2001:db8::1"

    # Missing client info falls back cleanly
    no_client = _make_connection(client=None)
    assert extract_client_ip(no_client, trusted_proxy_hops=0) == "unknown"


async def test_sliding_window_rate_limiter_enforces_exact_window_and_bounds_memory() -> None:
    clock = _ManualClock(initial=1000.0)
    limiter = InMemorySlidingWindowRateLimiter(max_entries=3, clock=clock)
    assert isinstance(limiter, RateLimiter)

    # First two requests in 60s window succeed
    d1 = await limiter.check("search", "203.0.113.1", limit=2, window_seconds=60)
    assert d1 == RateLimitDecision(allowed=True, limit=2, remaining=1, retry_after=None)

    clock.advance(10.0)
    d2 = await limiter.check("search", "203.0.113.1", limit=2, window_seconds=60)
    assert d2 == RateLimitDecision(allowed=True, limit=2, remaining=0, retry_after=None)

    # Third request at t=1020 is denied; oldest request (t=1000) expires at t=1060 -> retry_after=40
    clock.advance(10.0)
    d3 = await limiter.check("search", "203.0.113.1", limit=2, window_seconds=60)
    assert d3 == RateLimitDecision(allowed=False, limit=2, remaining=0, retry_after=40)

    # Independent bucket and independent IP remain unaffected
    other_bucket = await limiter.check("metadata", "203.0.113.1", limit=2, window_seconds=60)
    assert other_bucket.allowed is True
    other_ip = await limiter.check("search", "203.0.113.2", limit=2, window_seconds=60)
    assert other_ip.allowed is True

    # Just before oldest expires (t=1059.5 -> 0.5s remaining -> rounds up to 1s)
    clock.advance(39.5)
    d4 = await limiter.check("search", "203.0.113.1", limit=2, window_seconds=60)
    assert d4.allowed is False
    assert d4.retry_after == 1

    # Once t=1060 arrives, oldest slot slides out -> allowed again; next denied until t=1070
    clock.advance(0.5)
    d5 = await limiter.check("search", "203.0.113.1", limit=2, window_seconds=60)
    assert d5 == RateLimitDecision(allowed=True, limit=2, remaining=0, retry_after=None)
    d6 = await limiter.check("search", "203.0.113.1", limit=2, window_seconds=60)
    assert d6 == RateLimitDecision(allowed=False, limit=2, remaining=0, retry_after=10)

    # Abusive flood of unique IPs stays bounded at max_entries=3
    for i in range(25):
        await limiter.check("search", f"198.51.100.{i}", limit=2, window_seconds=60)
    assert limiter.tracked_entry_count() <= 3

    # Advancing past window lazily evicts stale entries
    clock.advance(61.0)
    assert limiter.evict_expired() >= 1
    assert limiter.tracked_entry_count() == 0


async def test_independent_per_ip_rate_limit_buckets_protect_search_metadata_and_downloads(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.services.download_manager.download_track", _instant_fake_download)

    clock = _ManualClock(initial=5000.0)
    track = _make_track(1)
    playlist = _make_playlist(1, [track])
    album = _make_album(1, [track])

    app = create_app(
        settings=_offline_settings(
            tmp_path,
            rate_limit_window_seconds=60,
            rate_limit_search_per_window=2,
            rate_limit_metadata_per_window=3,
            rate_limit_download_per_window=2,
            max_active_jobs_per_ip=5,
        ),
        spotify_transport=make_mock_spotify_transport(
            tracks=[track],
            playlists=[playlist],
            albums=[album],
        ),
        clock=clock,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        # 1. Search bucket (/search + /search/tracks share limit=2)
        assert (await client.get("/search", params={"query": "hello"})).status_code == 200
        assert (await client.get("/search/tracks", params={"query": "hello"})).status_code == 200
        search_limited = await client.get("/search", params={"query": "hello"})
        assert search_limited.status_code == 429
        assert int(search_limited.headers["retry-after"]) == 60
        assert search_limited.json()["code"] == "rate_limit_exceeded"
        assert search_limited.json()["retry_after"] == 60

        # 2. Metadata bucket (/track, /playlist, /album share independent limit=3)
        assert (await client.get(f"/track/{track.spotify_id}")).status_code == 200
        assert (await client.get(f"/playlist/{playlist.spotify_id}")).status_code == 200
        assert (await client.get(f"/album/{album.spotify_id}")).status_code == 200
        meta_limited = await client.get(f"/track/{track.spotify_id}")
        assert meta_limited.status_code == 429
        assert int(meta_limited.headers["retry-after"]) == 60
        assert meta_limited.json()["code"] == "rate_limit_exceeded"

        # 3. Download Job creation bucket (/download/* routes share independent limit=2)
        r_dl1 = await client.post("/download/track", json={"spotify_id": track.spotify_id})
        r_dl2 = await client.post("/download/playlist", json={"spotify_id": playlist.spotify_id})
        assert r_dl1.status_code == 200
        assert r_dl2.status_code == 200
        dl_limited = await client.post("/download/album", json={"spotify_id": album.spotify_id})
        assert dl_limited.status_code == 429
        assert int(dl_limited.headers["retry-after"]) == 60
        assert dl_limited.json()["code"] == "rate_limit_exceeded"

        # 4. Health & status polling endpoints are NOT blocked by exhausted creation/search buckets
        assert (await client.get("/health")).status_code == 200
        job_id = r_dl1.json()["job_id"]
        assert (await client.get(f"/download/{job_id}")).status_code == 200

        # 5. Sliding window expires deterministically with clock -> all buckets recover
        clock.advance(60.0)
        assert (await client.get("/search", params={"query": "hello"})).status_code == 200
        assert (await client.get(f"/track/{track.spotify_id}")).status_code == 200
        assert (
            await client.post("/download/album", json={"spotify_id": album.spotify_id})
        ).status_code == 200


@pytest.mark.parametrize("trusted_hops", [0, 1, 2])
async def test_xff_spoof_resistance_enforces_rate_limits_across_trusted_hop_modes(
    tmp_path: Path,
    trusted_hops: int,
) -> None:
    clock = _ManualClock(initial=2000.0)
    track = _make_track(2)
    app = create_app(
        settings=_offline_settings(
            tmp_path,
            trusted_proxy_hops=trusted_hops,
            rate_limit_window_seconds=60,
            rate_limit_metadata_per_window=2,
        ),
        spotify_transport=make_mock_spotify_transport(tracks=[track]),
        clock=clock,
    )

    def _attacker_headers(spoof_octet: int) -> dict[str, str]:
        if trusted_hops == 0:
            # Direct mode: attacker sends fake XFF hoping to bypass peer IP limit
            return {"X-Forwarded-For": f"198.51.100.{spoof_octet}"}
        if trusted_hops == 1:
            # 1 trusted proxy: attacker prepends fake left IP, proxy appends real IP 203.0.113.10
            return {"X-Forwarded-For": f"198.51.100.{spoof_octet}, 203.0.113.10"}
        # 2 trusted proxies: spoofed left IP, P1 appends 203.0.113.10, P2 appends 172.68.0.1
        return {"X-Forwarded-For": f"198.51.100.{spoof_octet}, 203.0.113.10, 172.68.0.1"}

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        assert (
            await client.get(f"/track/{track.spotify_id}", headers=_attacker_headers(1))
        ).status_code == 200
        assert (
            await client.get(f"/track/{track.spotify_id}", headers=_attacker_headers(2))
        ).status_code == 200

        # Third request with a new spoofed left IP MUST still be blocked with 429!
        blocked = await client.get(f"/track/{track.spotify_id}", headers=_attacker_headers(3))
        assert blocked.status_code == 429
        assert blocked.json()["code"] == "rate_limit_exceeded"
        assert int(blocked.headers["retry-after"]) == 60

        # When trusted_proxy_hops > 0, a genuinely different client IP behind proxy is unaffected
        if trusted_hops == 1:
            other_headers = {"X-Forwarded-For": "203.0.113.99"}
            assert (
                await client.get(f"/track/{track.spotify_id}", headers=other_headers)
            ).status_code == 200
        elif trusted_hops == 2:
            other_headers = {"X-Forwarded-For": "203.0.113.99, 172.68.0.1"}
            assert (
                await client.get(f"/track/{track.spotify_id}", headers=other_headers)
            ).status_code == 200


async def test_swappable_custom_rate_limiter_protocol_integrates_with_create_app(
    tmp_path: Path,
) -> None:
    observed_calls: list[tuple[str, str, int, float]] = []

    class _StubRateLimiter:
        async def check(
            self,
            bucket: str,
            key: str,
            *,
            limit: int,
            window_seconds: float,
        ) -> RateLimitDecision:
            observed_calls.append((bucket, key, limit, window_seconds))
            return RateLimitDecision(allowed=False, limit=limit, remaining=0, retry_after=17)

    stub = _StubRateLimiter()
    assert isinstance(stub, RateLimiter)

    track = _make_track(3)
    app = create_app(
        settings=_offline_settings(
            tmp_path,
            rate_limit_window_seconds=45,
            rate_limit_search_per_window=7,
        ),
        spotify_transport=make_mock_spotify_transport(tracks=[track]),
        rate_limiter=stub,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        res = await client.get("/search", params={"query": "test"})

    assert res.status_code == 429
    assert res.headers["retry-after"] == "17"
    assert res.json()["code"] == "rate_limit_exceeded"
    assert res.json()["retry_after"] == 17
    assert observed_calls == [("search", "127.0.0.1", 7, 45.0)]


async def test_per_ip_active_job_cap_returns_429_and_releases_on_complete_cancel_fail(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    import threading

    from app.models import DownloadStatus

    t1 = _make_track(10, name="Hold One")
    t2 = _make_track(11, name="Hold Two")
    t3 = _make_track(12, name="Third Track")
    t_fail = _make_track(13, name="Always Fails")
    t_other = _make_track(14, name="Client B Track")
    playlist = _make_playlist(10, [t3])
    album = _make_album(10, [t3])

    gate_1 = threading.Event()
    gate_2 = threading.Event()
    started_1 = threading.Event()
    started_2 = threading.Event()

    def _controlled_download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        on_progress(50.0)
        if track.spotify_id == t1.spotify_id:
            started_1.set()
            gate_1.wait(timeout=5.0)
        elif track.spotify_id == t2.spotify_id:
            started_2.set()
            gate_2.wait(timeout=5.0)
        elif track.spotify_id == t_fail.spotify_id:
            raise ValueError("No YouTube match found for Always Fails")
        _instant_fake_download(track, output_dir, on_progress)

    monkeypatch.setattr("app.services.download_manager.download_track", _controlled_download)

    upstream_lookups: list[str] = []
    base_transport = make_mock_spotify_transport(
        tracks=[t1, t2, t3, t_fail, t_other],
        playlists=[playlist],
        albums=[album],
    )

    async def _counting_handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.spotify.com":
            upstream_lookups.append(request.url.path)
        return await base_transport.handle_async_request(request)

    app = create_app(
        settings=_offline_settings(
            tmp_path,
            trusted_proxy_hops=1,
            max_active_jobs=10,
            max_active_jobs_per_ip=2,
            rate_limit_download_per_window=50,
        ),
        spotify_transport=httpx.MockTransport(_counting_handler),
    )

    async def _wait_status(
        client: httpx.AsyncClient, job_id: str, expected: set[str]
    ) -> dict[str, object]:
        for _ in range(150):
            res = await client.get(f"/download/{job_id}")
            if res.status_code == 200 and res.json()["status"] in expected:
                return res.json()
            await asyncio.sleep(0.01)
        raise AssertionError(f"Job {job_id} did not reach {expected}")

    client_a = {"X-Forwarded-For": "203.0.113.10"}
    client_a_spoofed = {"X-Forwarded-For": "198.51.100.77, 203.0.113.10"}
    client_b = {"X-Forwarded-For": "203.0.113.20"}

    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            r1 = await client.post(
                "/download/track", json={"spotify_id": t1.spotify_id}, headers=client_a
            )
            r2 = await client.post(
                "/download/track", json={"spotify_id": t2.spotify_id}, headers=client_a
            )
            assert r1.status_code == 200
            assert r2.status_code == 200
            job_1 = r1.json()["job_id"]
            job_2 = r2.json()["job_id"]

            for _ in range(100):
                if started_1.is_set() and started_2.is_set():
                    break
                await asyncio.sleep(0.01)
            assert started_1.is_set() and started_2.is_set()

            lookups_before_cap = len(upstream_lookups)

            # 3rd concurrent job for Client A fails fast (zero Spotify calls!) across all 3 routes
            for endpoint, payload in (
                ("/download/track", {"spotify_id": t3.spotify_id}),
                ("/download/playlist", {"spotify_id": playlist.spotify_id}),
                ("/download/album", {"spotify_id": album.spotify_id}),
            ):
                blocked = await client.post(endpoint, json=payload, headers=client_a_spoofed)
                assert blocked.status_code == 429
                assert int(blocked.headers["retry-after"]) >= 1
                body = blocked.json()
                assert body["code"] == "active_job_limit_exceeded"
                assert isinstance(body["retry_after"], int) and body["retry_after"] >= 1
            assert len(upstream_lookups) == lookups_before_cap

            # Different Client B is NOT blocked by Client A's active job cap
            rb = await client.post(
                "/download/track", json={"spotify_id": t_other.spotify_id}, headers=client_b
            )
            assert rb.status_code == 200
            await _wait_status(client, rb.json()["job_id"], {DownloadStatus.COMPLETED.value})

            # 1. Completing job_1 releases a slot for Client A even while Artifact stays live
            gate_1.set()
            await _wait_status(client, job_1, {DownloadStatus.COMPLETED.value})
            assert (await client.head(f"/download/{job_1}/file")).status_code == 200

            # 2. Failed job releases its IP slot cleanly (no slot leak on failure)
            r_fail = await client.post(
                "/download/track", json={"spotify_id": t_fail.spotify_id}, headers=client_a
            )
            assert r_fail.status_code == 200
            await _wait_status(client, r_fail.json()["job_id"], {DownloadStatus.FAILED.value})

            # 3. Cancelling job_2 releases the remaining active slot cleanly
            del_res = await client.delete(f"/download/{job_2}")
            assert del_res.status_code == 200
            assert app.state.download_manager.active_job_count_for_ip("203.0.113.10") == 0

            # Client A can now launch 2 fresh jobs again without hitting 429
            r3 = await client.post(
                "/download/track", json={"spotify_id": t3.spotify_id}, headers=client_a
            )
            assert r3.status_code == 200
            await _wait_status(client, r3.json()["job_id"], {DownloadStatus.COMPLETED.value})
            assert app.state.download_manager.active_job_count_for_ip("203.0.113.10") == 0
    finally:
        gate_1.set()
        gate_2.set()


async def test_per_ip_active_job_cap_enforced_atomically_under_concurrent_post_race(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    import threading

    tracks = [_make_track(20 + i) for i in range(5)]
    release = threading.Event()

    def _blocking_download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        release.wait(timeout=5.0)
        _instant_fake_download(track, output_dir, on_progress)

    monkeypatch.setattr("app.services.download_manager.download_track", _blocking_download)

    base_transport = make_mock_spotify_transport(tracks=tracks)

    async def _slow_spotify(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/v1/tracks/"):
            await asyncio.sleep(0.03)
        return await base_transport.handle_async_request(request)

    app = create_app(
        settings=_offline_settings(
            tmp_path,
            max_active_jobs=10,
            max_active_jobs_per_ip=2,
            rate_limit_download_per_window=50,
        ),
        spotify_transport=httpx.MockTransport(_slow_spotify),
    )

    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            responses = await asyncio.gather(
                *[client.post("/download/track", json={"spotify_id": t.spotify_id}) for t in tracks]
            )
            statuses = sorted(r.status_code for r in responses)
            assert statuses == [200, 200, 429, 429, 429]
            assert app.state.download_manager.active_job_count() == 2
            assert app.state.download_manager.active_job_count_for_ip("127.0.0.1") == 2
            release.set()
    finally:
        release.set()


async def test_disk_circuit_breaker_trips_on_temp_budget_and_low_free_space_and_recovers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    from app.models import DownloadStatus

    monkeypatch.setattr("app.services.download_manager.download_track", _instant_fake_download)

    track = _make_track(30)
    playlist = _make_playlist(30, [track])
    album = _make_album(30, [track])

    mib = 1024 * 1024
    probe_state = {
        "used_bytes": 100 * mib,
        "free_bytes": 512 * mib,
    }

    upstream_lookups: list[str] = []
    base_transport = make_mock_spotify_transport(
        tracks=[track],
        playlists=[playlist],
        albums=[album],
    )

    async def _counting_handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.spotify.com":
            upstream_lookups.append(request.url.path)
        return await base_transport.handle_async_request(request)

    app = create_app(
        settings=_offline_settings(
            tmp_path,
            max_temp_disk_mb=1024,
            min_free_disk_mb=128,
            rate_limit_download_per_window=50,
            max_active_jobs_per_ip=5,
        ),
        spotify_transport=httpx.MockTransport(_counting_handler),
        disk_probe=DiskUsageProbe(
            temp_used_bytes=lambda: probe_state["used_bytes"],
            disk_free_bytes=lambda _path: probe_state["free_bytes"],
        ),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        # Healthy disk -> Download Job succeeds and produces live Artifact
        ok_res = await client.post("/download/track", json={"spotify_id": track.spotify_id})
        assert ok_res.status_code == 200
        existing_job_id = ok_res.json()["job_id"]
        for _ in range(100):
            st = await client.get(f"/download/{existing_job_id}")
            if st.json()["status"] == DownloadStatus.COMPLETED.value:
                break
            await asyncio.sleep(0.01)

        lookups_before_trip = len(upstream_lookups)

        # (a) Active temp usage >= max_temp_disk_mb (1024 MiB) trips breaker across all 3 POSTs
        probe_state["used_bytes"] = 1024 * mib
        for endpoint, payload in (
            ("/download/track", {"spotify_id": track.spotify_id}),
            ("/download/playlist", {"spotify_id": playlist.spotify_id}),
            ("/download/album", {"spotify_id": album.spotify_id}),
        ):
            tripped = await client.post(endpoint, json=payload)
            assert tripped.status_code == 503
            assert int(tripped.headers["retry-after"]) >= 1
            body = tripped.json()
            assert body["code"] == "disk_budget_exceeded"
            assert isinstance(body["retry_after"], int) and body["retry_after"] >= 1
            assert isinstance(body["detail"], str) and body["detail"]

        # Fail-fast: zero Spotify API calls made while circuit breaker is open
        assert len(upstream_lookups) == lookups_before_trip

        # Existing Artifact downloads and browse endpoints remain operational while tripped
        assert (await client.get(f"/download/{existing_job_id}/file")).status_code == 200
        assert (await client.get(f"/track/{track.spotify_id}")).status_code == 200

        # Recover temp usage below budget -> new Download Job succeeds again
        probe_state["used_bytes"] = 512 * mib
        recovered_a = await client.post("/download/track", json={"spotify_id": track.spotify_id})
        assert recovered_a.status_code == 200

        # (b) Free disk space < min_free_disk_mb (128 MiB) also trips circuit breaker
        probe_state["free_bytes"] = 64 * mib
        low_free = await client.post("/download/track", json={"spotify_id": track.spotify_id})
        assert low_free.status_code == 503
        assert int(low_free.headers["retry-after"]) >= 1
        assert low_free.json()["code"] == "disk_budget_exceeded"

        # Recover free space -> new Download Job succeeds again
        probe_state["free_bytes"] = 256 * mib
        recovered_b = await client.post("/download/track", json={"spotify_id": track.spotify_id})
        assert recovered_b.status_code == 200


async def test_disk_circuit_breaker_uses_readiness_probe_and_real_cleanup_temp_usage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    from app.models import DownloadStatus
    from app.services.cleanup import CleanupManager
    from app.services.download_manager import DownloadManager

    mib = 1024 * 1024
    track_big = _make_track(31, name="Large Temp Artifact")
    track_next = _make_track(32, name="Follow Up Track")

    def _one_mib_download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        on_progress(97.0)
        safe_name = _sanitize_filename_part(track.name) or "track"
        (Path(output_dir) / f"{safe_name}.mp3").write_bytes(b"ID3" + b"\x00" * mib)

    monkeypatch.setattr("app.services.download_manager.download_track", _one_mib_download)

    # 1. Verify ReadinessProbes.disk_free_bytes automatically drives the circuit breaker seam
    free_state = {"free_bytes": 64 * mib}
    app_readiness = create_app(
        settings=_offline_settings(tmp_path / "r", min_free_disk_mb=128),
        spotify_transport=make_mock_spotify_transport(tracks=[track_next]),
        readiness_probes=ReadinessProbes(disk_free_bytes=lambda _path: free_state["free_bytes"]),
    )
    async with (
        app_readiness.router.lifespan_context(app_readiness),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_readiness),
            base_url="http://test",
        ) as client,
    ):
        denied = await client.post("/download/track", json={"spotify_id": track_next.spotify_id})
        assert denied.status_code == 503
        assert denied.json()["code"] == "disk_budget_exceeded"
        assert int(denied.headers["retry-after"]) >= 1

        free_state["free_bytes"] = 512 * mib
        allowed = await client.post("/download/track", json={"spotify_id": track_next.spotify_id})
        assert allowed.status_code == 200

    # 2. Verify real CleanupManager.total_temp_bytes() trips budget and recovers after expiry
    settings = _offline_settings(tmp_path / "real")
    cleanup = CleanupManager(temp_dir=tmp_path / "real" / "tmp", artifact_ttl_seconds=300)
    manager = DownloadManager(
        cleanup=cleanup,
        settings=settings,
        max_temp_disk_mb=1,
        min_free_disk_mb=1,
        disk_probe=DiskUsageProbe(disk_free_bytes=lambda _path: 512 * mib),
    )
    app_real = create_app(
        settings=settings,
        download_manager=manager,
        spotify_transport=make_mock_spotify_transport(tracks=[track_big, track_next]),
    )
    async with (
        app_real.router.lifespan_context(app_real),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_real),
            base_url="http://test",
        ) as client,
    ):
        r1 = await client.post("/download/track", json={"spotify_id": track_big.spotify_id})
        assert r1.status_code == 200
        job_1 = r1.json()["job_id"]
        for _ in range(100):
            st = await client.get(f"/download/{job_1}")
            if st.json()["status"] == DownloadStatus.COMPLETED.value:
                break
            await asyncio.sleep(0.01)

        assert cleanup.total_temp_bytes() >= mib

        # Real 1 MiB Artifact on disk trips the 1 MiB temp-disk circuit breaker
        tripped = await client.post("/download/track", json={"spotify_id": track_next.spotify_id})
        assert tripped.status_code == 503
        assert tripped.json()["code"] == "disk_budget_exceeded"

        # Removing the expired Artifact frees disk usage -> circuit breaker immediately recovers
        manager.remove_job_dir(job_1)
        assert cleanup.total_temp_bytes() == 0
        recovered = await client.post("/download/track", json={"spotify_id": track_next.spotify_id})
        assert recovered.status_code == 200


async def test_strict_cors_preflight_and_error_responses_never_reflect_disallowed_origins(
    tmp_path: Path,
) -> None:
    clock = _ManualClock(initial=3000.0)
    track = _make_track(40)
    app = create_app(
        settings=_offline_settings(
            tmp_path,
            app_env="production",
            cors_origins=["HTTPS://Spotidex.Vercel.App/"],
            rate_limit_window_seconds=60,
            rate_limit_metadata_per_window=1,
        ),
        spotify_transport=make_mock_spotify_transport(tracks=[track]),
        clock=clock,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        assert app.state.settings.cors_origins == ["https://spotidex.vercel.app"]

        # 1. Preflight OPTIONS allowed vs disallowed
        allowed_preflight = await client.options(
            "/download/track",
            headers={
                "Origin": "https://spotidex.vercel.app",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert allowed_preflight.status_code == 200
        assert (
            allowed_preflight.headers.get("access-control-allow-origin")
            == "https://spotidex.vercel.app"
        )

        evil_preflight = await client.options(
            "/download/track",
            headers={
                "Origin": "https://evil.example.com",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert evil_preflight.status_code == 400
        assert "access-control-allow-origin" not in evil_preflight.headers

        # 2. Normal request & 429 error expose CORS + Retry-After ONLY to allowed origin
        ok_res = await client.get(
            f"/track/{track.spotify_id}",
            headers={"Origin": "https://spotidex.vercel.app"},
        )
        assert ok_res.status_code == 200
        assert ok_res.headers.get("access-control-allow-origin") == "https://spotidex.vercel.app"

        limited_allowed = await client.get(
            f"/track/{track.spotify_id}",
            headers={"Origin": "https://spotidex.vercel.app"},
        )
        assert limited_allowed.status_code == 429
        assert (
            limited_allowed.headers.get("access-control-allow-origin")
            == "https://spotidex.vercel.app"
        )
        assert "Retry-After" in limited_allowed.headers.get("access-control-expose-headers", "")

        limited_evil = await client.get(
            f"/track/{track.spotify_id}",
            headers={"Origin": "https://evil.example.com"},
        )
        assert limited_evil.status_code == 429
        assert "access-control-allow-origin" not in limited_evil.headers


def test_websocket_enforces_origin_allowlist_wildcard_and_same_origin_modes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from starlette.testclient import TestClient, WebSocketDenialResponse
    from starlette.websockets import WebSocketDisconnect

    monkeypatch.setattr("app.services.download_manager.download_track", _instant_fake_download)
    track = _make_track(41)

    # 1. Explicit allowlist mode (production)
    app = create_app(
        settings=_offline_settings(
            tmp_path / "allowlist",
            app_env="production",
            cors_origins=["https://spotidex.vercel.app"],
        ),
        spotify_transport=make_mock_spotify_transport(tracks=[track]),
    )
    with TestClient(app) as client:
        post_res = client.post("/download/track", json={"spotify_id": track.spotify_id})
        assert post_res.status_code == 200
        job_id = post_res.json()["job_id"]

        # Disallowed origins rejected with HTTP 403 BEFORE accept (even for missing job IDs)
        for bad_origin in (
            "https://evil.example.com",
            "http://spotidex.vercel.app",
            "https://spotidex.vercel.app.evil.com",
            "null",
            "",
        ):
            for target_id in (job_id, "nonexistent-job-id"):
                with (
                    pytest.raises(WebSocketDenialResponse) as exc_info,
                    client.websocket_connect(
                        f"/download/{target_id}/status",
                        headers={
                            "Origin": bad_origin,
                            "X-Request-ID": "ws-deny-req-1",
                        },
                    ),
                ):
                    pass
                assert exc_info.value.status_code == 403
                assert exc_info.value.headers.get("x-request-id") == "ws-deny-req-1"
                assert exc_info.value.json()["code"] == "origin_not_allowed"

        # Allowed origin (including mixed-case scheme/host) succeeds and streams snapshot
        for good_origin in ("https://spotidex.vercel.app", "HTTPS://Spotidex.Vercel.App/"):
            with client.websocket_connect(
                f"/download/{job_id}/status",
                headers={"Origin": good_origin},
            ) as ws:
                snapshot = ws.receive_json()
                assert snapshot["job_id"] == job_id

        # Non-browser client without Origin header is allowed cleanly
        with client.websocket_connect(f"/download/{job_id}/status") as ws:
            snapshot = ws.receive_json()
            assert snapshot["job_id"] == job_id

    # 2. Wildcard mode (development only) allows any Origin
    dev_app = create_app(
        settings=_offline_settings(
            tmp_path / "wildcard",
            app_env="development",
            cors_origins=["*"],
        ),
    )
    with TestClient(dev_app) as client:
        with (
            client.websocket_connect(
                "/download/missing-job/status",
                headers={"Origin": "https://any-dev-origin.example.com"},
            ) as ws,
            pytest.raises(WebSocketDisconnect) as exc_info,
        ):
            ws.receive_json()
        assert exc_info.value.code == 4004

    # 3. Empty allowlist (same-origin only) rejects cross-origin but permits matching Host
    same_origin_app = create_app(
        settings=_offline_settings(
            tmp_path / "same_origin",
            app_env="production",
            cors_origins=[],
        ),
    )
    with TestClient(same_origin_app) as client:
        with (
            pytest.raises(WebSocketDenialResponse) as exc_info,
            client.websocket_connect(
                "/download/missing-job/status",
                headers={"Origin": "https://evil.example.com"},
            ),
        ):
            pass
        assert exc_info.value.status_code == 403

        with (
            client.websocket_connect(
                "/download/missing-job/status",
                headers={"Origin": "http://testserver"},
            ) as ws,
            pytest.raises(WebSocketDisconnect) as ws_exc,
        ):
            ws.receive_json()
        assert ws_exc.value.code == 4004


async def test_websocket_origin_rejection_falls_back_to_close_1008_without_denial_extension(
    tmp_path: Path,
) -> None:
    from starlette.types import Message

    app = create_app(
        settings=_offline_settings(
            tmp_path,
            app_env="production",
            cors_origins=["https://spotidex.vercel.app"],
        ),
    )
    sent_messages: list[Message] = []

    async def receive() -> Message:
        return {"type": "websocket.connect"}

    async def send(message: Message) -> None:
        sent_messages.append(message)

    scope = {
        "type": "websocket",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "scheme": "ws",
        "path": "/download/some-job/status",
        "raw_path": b"/download/some-job/status",
        "query_string": b"",
        "headers": [
            (b"host", b"api.example.com"),
            (b"origin", b"https://evil.example.com"),
        ],
        "client": ("203.0.113.5", 54321),
        "server": ("api.example.com", 443),
        "subprotocols": [],
        "extensions": {},
    }

    async with app.router.lifespan_context(app):
        await app(scope, receive, send)

    assert sent_messages == [
        {
            "type": "websocket.close",
            "code": 1008,
            "reason": "Origin not allowed",
        }
    ]


async def test_independent_per_bucket_rate_limit_windows_recover_on_their_own_schedules(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.services.download_manager.download_track", _instant_fake_download)

    clock = _ManualClock(initial=6000.0)
    track = _make_track(50)
    app = create_app(
        settings=_offline_settings(
            tmp_path,
            rate_limit_window_seconds=60,
            rate_limit_search_per_window=1,
            rate_limit_search_window_seconds=10,
            rate_limit_download_per_window=1,
            rate_limit_download_window_seconds=120,
            max_active_jobs_per_ip=5,
        ),
        spotify_transport=make_mock_spotify_transport(tracks=[track]),
        clock=clock,
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        assert (await client.get("/search", params={"query": "hello"})).status_code == 200
        assert (
            await client.post("/download/track", json={"spotify_id": track.spotify_id})
        ).status_code == 200

        search_429 = await client.get("/search", params={"query": "hello"})
        dl_429 = await client.post("/download/track", json={"spotify_id": track.spotify_id})
        assert search_429.status_code == 429 and search_429.json()["retry_after"] == 10
        assert dl_429.status_code == 429 and dl_429.json()["retry_after"] == 120

        # Advancing 15s recovers search (10s window) while download (120s window) has 105s left
        clock.advance(15.0)
        assert (await client.get("/search", params={"query": "hello"})).status_code == 200
        still_dl_429 = await client.post("/download/track", json={"spotify_id": track.spotify_id})
        assert still_dl_429.status_code == 429
        assert still_dl_429.json()["retry_after"] == 105


async def test_abandoned_job_auto_cancel_releases_per_ip_active_job_slot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    import threading

    from app.models import DownloadStatus

    clock = _ManualClock(initial=7000.0)
    t1 = _make_track(51, name="Abandoned Slot")
    t2 = _make_track(52, name="Fresh After Abandon")
    started = threading.Event()
    release = threading.Event()

    def _download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        on_progress(25.0)
        if track.spotify_id == t1.spotify_id:
            started.set()
            try:
                release.wait(timeout=5.0)
                _instant_fake_download(track, output_dir, on_progress)
            except OSError:
                pass
            return
        _instant_fake_download(track, output_dir, on_progress)

    monkeypatch.setattr("app.services.download_manager.download_track", _download)

    app = create_app(
        settings=_offline_settings(
            tmp_path,
            max_active_jobs_per_ip=1,
            abandonment_grace_seconds=60,
            rate_limit_download_per_window=20,
        ),
        spotify_transport=make_mock_spotify_transport(tracks=[t1, t2]),
        clock=clock,
    )

    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            r1 = await client.post("/download/track", json={"spotify_id": t1.spotify_id})
            assert r1.status_code == 200
            job_1 = r1.json()["job_id"]
            for _ in range(100):
                if started.is_set():
                    break
                await asyncio.sleep(0.01)
            assert started.is_set()

            # At max_active_jobs_per_ip=1, second job is rejected with 429
            blocked = await client.post("/download/track", json={"spotify_id": t2.spotify_id})
            assert blocked.status_code == 429
            assert blocked.json()["code"] == "active_job_limit_exceeded"

            # Abandonment watcher cancels job_1 -> releases IP slot cleanly
            clock.advance(61.0)
            for _ in range(100):
                snap = app.state.download_manager.get_job(job_1)
                if snap is not None and snap.status == DownloadStatus.CANCELLED:
                    break
                await asyncio.sleep(0.01)

            assert app.state.download_manager.active_job_count_for_ip("127.0.0.1") == 0
            recovered = await client.post("/download/track", json={"spotify_id": t2.spotify_id})
            assert recovered.status_code == 200
    finally:
        release.set()


async def test_disk_circuit_breaker_handles_os_error_cleanly_as_503(tmp_path: Path) -> None:
    track = _make_track(53)

    def _failing_disk_probe(_path: Path) -> int:
        raise OSError("simulated statvfs failure on /secret/internal/path")

    app = create_app(
        settings=_offline_settings(tmp_path),
        spotify_transport=make_mock_spotify_transport(tracks=[track]),
        disk_probe=DiskUsageProbe(disk_free_bytes=_failing_disk_probe),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        res = await client.post("/download/track", json={"spotify_id": track.spotify_id})

    assert res.status_code == 503
    assert int(res.headers["retry-after"]) >= 1
    body = res.json()
    assert body["code"] == "disk_budget_exceeded"
    assert "/secret/internal/path" not in body["detail"]
