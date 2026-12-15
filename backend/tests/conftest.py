import asyncio
import os
import tempfile
from collections.abc import AsyncIterator, Generator

import pytest
from dotenv import load_dotenv

from app.models import TrackModel
from app.services.spotify import SpotifyService

# Designated 16-second test track ("Effullmee" by Secret Dakota Ring)
TEST_TRACK_ID = "5ER4CebTR7M7JEV9XE5quI"
TEST_ALBUM_ID = "5GZWiluhlQ3tpn9gdIxpaT"
TEST_PLAYLIST_ID = "7DgPQwzEoUVfQYBiMLER9Z"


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
