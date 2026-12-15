import concurrent.futures
import threading
from pathlib import Path
from typing import Any, Literal

import pytest

from app.models import TrackModel
from app.services.cache import SQLiteCacheStore
from app.services.source_matcher import (
    SOURCE_MATCH_CACHE_KEY_PREFIX,
    SourceMatcher,
    SourceMatchNotFoundError,
    SourceMatchTransientError,
    default_ytmusic_search,
)


class _ManualClock:
    def __init__(self, initial: float = 1_700_000_000.0) -> None:
        self._now = initial

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


def _make_track(
    *,
    spotify_id: str = "5ER4CebTR7M7JEV9XE5quI",
    name: str = "Midnight City",
    artists: list[str] | None = None,
    album_name: str = "Hurry Up, We're Dreaming",
    year: str = "2011",
    duration_seconds: int = 243,
) -> TrackModel:
    return TrackModel(
        spotify_id=spotify_id,
        name=name,
        cover_url="",
        artists=artists if artists is not None else ["M83"],
        album_name=album_name,
        year=year,
        duration_seconds=duration_seconds,
    )


async def test_source_matcher_fetches_up_to_five_songs_and_picks_best_scored_candidate() -> None:
    calls: list[tuple[str, Literal["songs", "videos"], int]] = []

    def fake_search(
        query: str,
        search_filter: Literal["songs", "videos"],
        limit: int,
    ) -> list[dict[str, Any]]:
        calls.append((query, search_filter, limit))
        assert search_filter == "songs"
        return [
            {
                "videoId": "loop1111111",
                "title": "Midnight City (1 Hour Loop)",
                "artists": [{"name": "M83"}],
                "duration_seconds": 3600,
                "resultType": "song",
            },
            {
                "videoId": "clip2222222",
                "title": "Midnight City",
                "artists": [{"name": "M83"}],
                "duration_seconds": 28,
                "resultType": "song",
            },
            {
                "videoId": "live3333333",
                "title": "Midnight City (Live at Coachella)",
                "artists": [{"name": "M83"}],
                "duration_seconds": 250,
                "resultType": "song",
            },
            {
                "videoId": "good4444444",
                "title": "Midnight City",
                "artists": [{"name": "M83"}],
                "duration_seconds": 244,
                "resultType": "song",
                "videoType": "MUSIC_VIDEO_TYPE_ATV",
            },
            {
                "videoId": "rmx55555555",
                "title": "Midnight City (Eric Prydz Private Remix)",
                "artists": [{"name": "M83"}],
                "duration_seconds": 362,
                "resultType": "song",
            },
        ]

    matcher = SourceMatcher(search_fn=fake_search)
    video_id = await matcher.resolve(_make_track())

    assert video_id == "good4444444"
    assert calls == [("Midnight City M83", "songs", 5)]


async def test_source_matcher_rejects_loops_previews_and_unrelated_tracks() -> None:
    calls: list[Literal["songs", "videos"]] = []

    def fake_search(
        _query: str,
        search_filter: Literal["songs", "videos"],
        _limit: int,
    ) -> list[dict[str, Any]]:
        calls.append(search_filter)
        if search_filter == "songs":
            return [
                {
                    "videoId": "loop1111111",
                    "title": "Midnight City (1 Hour Loop)",
                    "artists": [{"name": "M83"}],
                    "duration_seconds": 3600,
                },
                {
                    "videoId": "clip2222222",
                    "title": "Midnight City",
                    "artists": [{"name": "M83"}],
                    "duration_seconds": 25,
                },
                {
                    "videoId": "wrong333333",
                    "title": "Completely Different Track",
                    "artists": [{"name": "Other Artist"}],
                    "duration_seconds": 243,
                },
            ]
        return [
            {
                "videoId": "long4444444",
                "title": "M83 - Midnight City 10 Hours",
                "artists": [{"name": "LoopsChannel"}],
                "duration_seconds": 36000,
            }
        ]

    matcher = SourceMatcher(search_fn=fake_search)
    with pytest.raises(SourceMatchNotFoundError) as exc_info:
        await matcher.resolve(_make_track())

    assert calls == ["songs", "videos"]
    assert exc_info.value.retryable is False
    assert exc_info.value.user_message == "No matching audio source found"


async def test_source_matcher_falls_back_to_videos_for_indie_or_missing_song_tracks() -> None:
    calls: list[tuple[str, Literal["songs", "videos"], int]] = []

    def fake_search(
        query: str,
        search_filter: Literal["songs", "videos"],
        limit: int,
    ) -> list[dict[str, Any]]:
        calls.append((query, search_filter, limit))
        if search_filter == "songs":
            return []
        return [
            {
                "videoId": "karaoke1111",
                "title": "M83 - Midnight City (Karaoke Version)",
                "artists": [{"name": "SingKing"}],
                "duration": "4:03",
                "resultType": "video",
            },
            {
                "videoId": "vidGood2222",
                "title": "M83 - Midnight City (Official Music Video)",
                "artists": [{"name": "M83VEVO"}],
                "duration": "4:05",
                "resultType": "video",
            },
        ]

    matcher = SourceMatcher(search_fn=fake_search)
    video_id = await matcher.resolve(_make_track())

    assert video_id == "vidGood2222"
    assert calls == [
        ("Midnight City M83", "songs", 5),
        ("Midnight City M83", "videos", 5),
    ]


async def test_source_matcher_falls_back_to_videos_when_song_has_version_mismatch() -> None:
    calls: list[Literal["songs", "videos"]] = []

    def fake_search(
        _query: str,
        search_filter: Literal["songs", "videos"],
        _limit: int,
    ) -> list[dict[str, Any]]:
        calls.append(search_filter)
        if search_filter == "songs":
            return [
                {
                    "videoId": "acoust11111",
                    "title": "Midnight City (Acoustic)",
                    "artists": [{"name": "M83"}],
                    "duration_seconds": 243,
                    "resultType": "song",
                }
            ]
        return [
            {
                "videoId": "studio22222",
                "title": "M83 - Midnight City (Official Audio)",
                "artists": [{"name": "M83"}],
                "duration_seconds": 244,
                "resultType": "video",
            }
        ]

    matcher = SourceMatcher(search_fn=fake_search)
    assert await matcher.resolve(_make_track()) == "studio22222"
    assert calls == ["songs", "videos"]


async def test_source_matcher_handles_short_tracks_diacritics_and_explicit_remixes() -> None:
    # 16-second track (like the designated live test track "Effullmee")
    short_track = _make_track(
        spotify_id="5ER4CebTR7M7JEV9XE5quI",
        name="Effullmee",
        artists=["Secret Dakota Ring"],
        album_name="Do Not Leave Baggage All the Way",
        duration_seconds=16,
    )

    def short_search(
        _query: str,
        _search_filter: Literal["songs", "videos"],
        _limit: int,
    ) -> list[dict[str, Any]]:
        return [
            {
                "videoId": "tooLong1111",
                "title": "Effullmee",
                "artists": [{"name": "Secret Dakota Ring"}],
                "duration_seconds": 120,
            },
            {
                "videoId": "tooTiny2222",
                "title": "Effullmee",
                "artists": [{"name": "Secret Dakota Ring"}],
                "duration_seconds": 2,
            },
            {
                "videoId": "exact16sec3",
                "title": "Effullmee",
                "artists": [{"name": "Secret Dakota Ring - Topic"}],
                "duration_seconds": 17,
            },
        ]

    assert await SourceMatcher(search_fn=short_search).resolve(short_track) == "exact16sec3"

    # Track with accents and explicit "(Remix)" qualifier
    remix_track = _make_track(
        spotify_id="remixTrack000000000001",
        name="Café Déjà Vu (Remix)",
        artists=["Beyoncé"],
        duration_seconds=210,
    )

    def remix_search(
        _query: str,
        _search_filter: Literal["songs", "videos"],
        _limit: int,
    ) -> list[dict[str, Any]]:
        return [
            {
                "videoId": "remixGood11",
                "title": "Cafe Deja Vu (Remix) [Official Audio]",
                "artists": [{"name": "Beyonce"}],
                "duration_seconds": 211,
            }
        ]

    assert await SourceMatcher(search_fn=remix_search).resolve(remix_track) == "remixGood11"


async def test_source_matcher_caches_in_sqlite_with_ttl_and_recovers_from_corrupt_entries(
    tmp_path: Path,
) -> None:
    clock = _ManualClock()
    cache = SQLiteCacheStore(tmp_path / "cache.sqlite3", clock=clock)
    search_count = 0

    def fake_search(
        _query: str,
        _search_filter: Literal["songs", "videos"],
        _limit: int,
    ) -> list[dict[str, Any]]:
        nonlocal search_count
        search_count += 1
        return [
            {
                "videoId": f"vidCache00{search_count}",
                "title": "Midnight City",
                "artists": [{"name": "M83"}],
                "duration_seconds": 243,
            }
        ]

    try:
        matcher = SourceMatcher(cache=cache, cache_ttl_seconds=3600, search_fn=fake_search)
        track = _make_track(spotify_id="0123456789abcdefghijkl")

        # 1. Cold lookup populates cache under source_match:v1:{spotify_id}
        first_id = await matcher.resolve(track)
        assert first_id == "vidCache001"
        assert search_count == 1
        assert await cache.get(f"{SOURCE_MATCH_CACHE_KEY_PREFIX}{track.spotify_id}") == (
            "vidCache001"
        )

        # 2. Second lookup hits cache with zero search calls
        second_id = await matcher.resolve(track)
        assert second_id == "vidCache001"
        assert search_count == 1

        # 3. Advancing clock past TTL expires cache entry and re-resolves
        clock.advance(3601.0)
        third_id = await matcher.resolve(track)
        assert third_id == "vidCache002"
        assert search_count == 2

        # 4. Corrupt cache entry degrades gracefully and re-resolves
        await cache.set(
            f"{SOURCE_MATCH_CACHE_KEY_PREFIX}{track.spotify_id}",
            "invalid-id-too-long-or-bad!",
            3600,
        )
        fourth_id = await matcher.resolve(track)
        assert fourth_id == "vidCache003"
        assert search_count == 3
    finally:
        await cache.close()


async def test_source_matcher_classifies_transient_search_errors_as_retryable() -> None:
    def timing_out_search(
        _query: str,
        _search_filter: Literal["songs", "videos"],
        _limit: int,
    ) -> list[dict[str, Any]]:
        raise TimeoutError("upstream read timed out")

    matcher = SourceMatcher(search_fn=timing_out_search)
    with pytest.raises(SourceMatchTransientError) as exc_info:
        await matcher.resolve(_make_track())

    assert exc_info.value.retryable is True
    assert exc_info.value.user_message == "Audio download timed out"


def test_default_ytmusic_search_creates_isolated_session_per_call_across_threads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created_instances: list[int] = []
    closed_sessions: list[int] = []
    lock = threading.Lock()
    barrier = threading.Barrier(4)

    class _FakeSession:
        def __init__(self, ident: int) -> None:
            self.ident = ident

        def close(self) -> None:
            with lock:
                closed_sessions.append(self.ident)

    class _FakeYTMusic:
        def __init__(self) -> None:
            with lock:
                ident = len(created_instances) + 1
                created_instances.append(ident)
            self._ident = ident
            self._session = _FakeSession(ident)

        def search(
            self,
            query: str,
            *,
            filter: str,
            limit: int,
        ) -> list[dict[str, Any]]:
            barrier.wait(timeout=2.0)
            return [
                {
                    "videoId": f"thread{self._ident:05d}",
                    "title": query,
                    "filter": filter,
                    "limit": limit,
                }
            ]

    monkeypatch.setattr("app.services.source_matcher.YTMusic", _FakeYTMusic)

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(default_ytmusic_search, f"track-{i}", "songs", 5) for i in range(4)]
        results = [f.result(timeout=5.0) for f in futures]

    assert len(created_instances) == 4
    assert sorted(closed_sessions) == [1, 2, 3, 4]
    returned_ids = {r[0]["videoId"] for r in results}
    assert len(returned_ids) == 4
