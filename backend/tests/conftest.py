import os
import tempfile
from collections.abc import Generator
from pathlib import Path

import pytest
from dotenv import load_dotenv

# Ensure environment variables (.env) are loaded before any tests run
load_dotenv()

from app.models import TrackModel
from app.services.spotify import SpotifyService

# Designated 16-second test track ("Effullmee" by Secret Dakota Ring)
TEST_TRACK_ID = "5ER4CebTR7M7JEV9XE5quI"
TEST_ALBUM_ID = "5GZWiluhlQ3tpn9gdIxpaT"
TEST_PLAYLIST_ID = "7DgPQwzEoUVfQYBiMLER9Z"


@pytest.fixture(scope="session")
def live_spotify_service() -> SpotifyService:
    client_id = os.getenv("CLIENT_ID", "")
    client_secret = os.getenv("CLIENT_SECRET", "")
    if not client_id or not client_secret:
        pytest.skip("Spotify CLIENT_ID and CLIENT_SECRET must be set in .env")
    return SpotifyService(client_id, client_secret)


@pytest.fixture(scope="session")
async def test_track_model(live_spotify_service: SpotifyService) -> TrackModel:
    return await live_spotify_service.get_track(TEST_TRACK_ID)


@pytest.fixture
def temp_download_dir() -> Generator[str, None, None]:
    """Provides a fresh temporary directory that is automatically cleaned up."""
    with tempfile.TemporaryDirectory(prefix="spotidex_test_") as tmpdir:
        yield tmpdir
