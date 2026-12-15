import pytest

from app.models import AlbumModel, PlaylistModel, SearchResults, TrackModel
from app.services.spotify import SpotifyService
from tests.conftest import TEST_ALBUM_ID, TEST_PLAYLIST_ID, TEST_TRACK_ID

pytestmark = pytest.mark.live


@pytest.mark.asyncio
async def test_live_search(live_spotify_service: SpotifyService) -> None:
    results: SearchResults = await live_spotify_service.search("Secret Dakota Ring", limit=5)

    assert len(results.tracks) > 0, "Expected search to return at least one track"
    assert len(results.albums) > 0, "Expected search to return at least one album"

    track = results.tracks[0]
    assert track.spotify_id != ""
    assert track.name != ""
    assert len(track.artists) > 0
    assert track.cover_url.startswith("http")
    assert track.duration_seconds > 0


@pytest.mark.asyncio
async def test_live_search_tracks(live_spotify_service: SpotifyService) -> None:
    tracks = await live_spotify_service.search_tracks("Effullmee", limit=3)
    assert len(tracks) > 0
    assert any("Secret Dakota Ring" in t.artists for t in tracks)


@pytest.mark.asyncio
async def test_live_get_track(live_spotify_service: SpotifyService) -> None:
    track: TrackModel = await live_spotify_service.get_track(TEST_TRACK_ID)

    assert track.spotify_id == TEST_TRACK_ID
    assert track.name == "Effullmee"
    assert "Secret Dakota Ring" in track.artists
    assert track.album_name == "Do Not Leave Baggage All the Way"
    assert track.year == "2004"
    assert track.duration_seconds == 16
    assert track.cover_url.startswith("http")
    assert track.track_number is not None and track.track_number > 0
    assert "Secret Dakota Ring" in track.album_artists


@pytest.mark.asyncio
async def test_live_get_album(live_spotify_service: SpotifyService) -> None:
    album: AlbumModel = await live_spotify_service.get_album(TEST_ALBUM_ID)

    assert album.spotify_id == TEST_ALBUM_ID
    assert album.name == "Do Not Leave Baggage All the Way"
    assert "Secret Dakota Ring" in album.artists
    assert len(album.tracks) == 13
    assert album.length == 13
    assert album.duration_seconds > 0
    assert album.cover_url.startswith("http")


@pytest.mark.asyncio
async def test_live_get_playlist(live_spotify_service: SpotifyService) -> None:
    playlist: PlaylistModel = await live_spotify_service.get_playlist(TEST_PLAYLIST_ID)

    assert playlist.spotify_id == TEST_PLAYLIST_ID
    assert playlist.name != ""
    assert playlist.creator != ""
    assert len(playlist.tracks) > 0
    assert playlist.length == len(playlist.tracks)
    assert playlist.duration_seconds == sum(t.duration_seconds for t in playlist.tracks)
