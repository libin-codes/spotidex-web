import asyncio
import os
import tempfile
import threading
from collections.abc import AsyncIterator, Callable, Generator, Sequence
from pathlib import Path
from typing import Any

import httpx
import pytest
from dotenv import load_dotenv

from app.models import AlbumModel, PlaylistModel, TrackModel
from app.services.downloader import PermanentAudioDownloadError, TrackDownloader
from app.services.source_matcher import SourceMatcher
from app.services.spotify import SpotifyService

# Designated 16-second test track ("Effullmee" by Secret Dakota Ring)
TEST_TRACK_ID = "5ER4CebTR7M7JEV9XE5quI"
TEST_ALBUM_ID = "5GZWiluhlQ3tpn9gdIxpaT"
TEST_PLAYLIST_ID = "7DgPQwzEoUVfQYBiMLER9Z"


def _track_to_spotify_json(track: TrackModel) -> dict[str, Any]:
    return {
        "id": track.spotify_id,
        "type": "track",
        "is_local": False,
        "name": track.name,
        "duration_ms": track.duration_seconds * 1000,
        "track_number": track.track_number or 1,
        "artists": [{"name": artist} for artist in track.artists],
        "album": {
            "name": track.album_name,
            "release_date": track.year,
            "images": [{"url": track.cover_url}] if track.cover_url else [],
            "artists": [{"name": artist} for artist in (track.album_artists or track.artists)],
        },
    }


def make_mock_spotify_transport(
    *,
    tracks: Sequence[TrackModel] = (),
    playlists: Sequence[PlaylistModel] = (),
    albums: Sequence[AlbumModel] = (),
) -> httpx.MockTransport:
    """Build an offline httpx.MockTransport serving Spotify OAuth + metadata JSON."""
    tracks_by_id = {track.spotify_id: track for track in tracks}
    playlists_by_id = {playlist.spotify_id: playlist for playlist in playlists}
    albums_by_id = {album.spotify_id: album for album in albums}

    def _handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://accounts.spotify.com/api/token":
            return httpx.Response(200, json={"access_token": "offline-token", "expires_in": 3600})

        path = request.url.path
        if path == "/v1/search":
            return httpx.Response(
                200,
                json={
                    "tracks": {"items": [_track_to_spotify_json(t) for t in tracks]},
                    "playlists": {
                        "items": [
                            {
                                "id": p.spotify_id,
                                "name": p.name,
                                "images": [{"url": p.cover_url}] if p.cover_url else [],
                                "owner": {"display_name": p.creator},
                                "tracks": {"total": p.length},
                            }
                            for p in playlists
                        ]
                    },
                    "albums": {
                        "items": [
                            {
                                "id": a.spotify_id,
                                "name": a.name,
                                "images": [{"url": a.cover_url}] if a.cover_url else [],
                                "artists": [{"name": artist} for artist in a.artists],
                                "total_tracks": a.length,
                            }
                            for a in albums
                        ]
                    },
                },
            )

        if path.startswith("/v1/tracks/"):
            track_id = path.removeprefix("/v1/tracks/")
            track = tracks_by_id.get(track_id)
            if track is not None:
                return httpx.Response(200, json=_track_to_spotify_json(track))

        if path.startswith("/v1/playlists/"):
            playlist_id = path.removeprefix("/v1/playlists/")
            playlist = playlists_by_id.get(playlist_id)
            if playlist is not None:
                return httpx.Response(
                    200,
                    json={
                        "id": playlist.spotify_id,
                        "name": playlist.name,
                        "images": [{"url": playlist.cover_url}] if playlist.cover_url else [],
                        "owner": {"display_name": playlist.creator},
                        "tracks": {
                            "total": len(playlist.tracks),
                            "next": None,
                            "items": [
                                {"track": _track_to_spotify_json(t)} for t in playlist.tracks
                            ],
                        },
                    },
                )

        if path.startswith("/v1/albums/"):
            album_id = path.removeprefix("/v1/albums/")
            album = albums_by_id.get(album_id)
            if album is not None:
                return httpx.Response(
                    200,
                    json={
                        "id": album.spotify_id,
                        "name": album.name,
                        "release_date": album.tracks[0].year if album.tracks else "",
                        "images": [{"url": album.cover_url}] if album.cover_url else [],
                        "artists": [{"name": artist} for artist in album.artists],
                        "tracks": {
                            "total": len(album.tracks),
                            "next": None,
                            "items": [
                                {
                                    "id": t.spotify_id,
                                    "type": "track",
                                    "is_local": False,
                                    "name": t.name,
                                    "duration_ms": t.duration_seconds * 1000,
                                    "track_number": t.track_number or idx + 1,
                                    "artists": [{"name": artist} for artist in t.artists],
                                }
                                for idx, t in enumerate(album.tracks)
                            ],
                        },
                    },
                )

        return httpx.Response(404, json={"error": {"status": 404, "message": "not found"}})

    return httpx.MockTransport(_handler)


class _StubTrackDownloader(TrackDownloader):
    """Offline TrackDownloader test seam wrapping a synchronous Track extraction stub."""

    def __init__(
        self,
        fn: Callable[[TrackModel, str, Callable[[float], None]], Path | None],
        *,
        source_matcher: SourceMatcher | None = None,
    ) -> None:
        self._source_matcher = source_matcher if source_matcher is not None else SourceMatcher()
        self._owns_cover_art_fetcher = False
        self._fn = fn

    async def download(
        self,
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
        *,
        cancel_event: threading.Event | None = None,
    ) -> Path:
        if cancel_event is not None and cancel_event.is_set():
            raise asyncio.CancelledError
        result = await asyncio.to_thread(self._fn, track, output_dir, on_progress)
        if isinstance(result, Path):
            return result
        candidates = sorted(Path(output_dir).glob("*.mp3"))
        if candidates:
            return candidates[0]
        raise PermanentAudioDownloadError("Audio extraction did not produce an MP3 file")


def make_stub_downloader(
    fn: Callable[[TrackModel, str, Callable[[float], None]], Path | None],
    *,
    source_matcher: SourceMatcher | None = None,
) -> TrackDownloader:
    """Wrap a sync fake Track extraction function as a TrackDownloader for create_app()."""
    return _StubTrackDownloader(fn, source_matcher=source_matcher)


def _load_live_spotify_credentials() -> tuple[str, str]:
    load_dotenv()
    client_id = os.getenv("CLIENT_ID", "")
    client_secret = os.getenv("CLIENT_SECRET", "")
    if not client_id or not client_secret:
        pytest.skip("Spotify CLIENT_ID and CLIENT_SECRET must be set in .env")
    return client_id, client_secret


@pytest.fixture
async def live_spotify_service() -> AsyncIterator[SpotifyService]:
    client_id, client_secret = _load_live_spotify_credentials()
    async with SpotifyService(client_id, client_secret) as service:
        yield service


@pytest.fixture(scope="session")
def test_track_model() -> TrackModel:
    client_id, client_secret = _load_live_spotify_credentials()

    async def _fetch_track() -> TrackModel:
        async with SpotifyService(client_id, client_secret) as service:
            return await service.get_track(TEST_TRACK_ID)

    return asyncio.run(_fetch_track())


@pytest.fixture
def temp_download_dir() -> Generator[str]:
    """Provides a fresh temporary directory that is automatically cleaned up."""
    with tempfile.TemporaryDirectory(prefix="spotidex_test_") as tmpdir:
        yield tmpdir
