import asyncio
import httpx
import pytest

from app.main import app
from app.models import DownloadStatus, TrackModel
from app.services.download_manager import DownloadManager
from tests.conftest import TEST_ALBUM_ID, TEST_TRACK_ID


@pytest.mark.asyncio
async def test_live_api_search() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/search", params={"query": "Secret Dakota Ring"})
        assert response.status_code == 200
        data = response.json()
        assert "tracks" in data
        assert "playlists" in data
        assert "albums" in data
        assert len(data["tracks"]) > 0


@pytest.mark.asyncio
async def test_live_api_track() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(f"/track/{TEST_TRACK_ID}")
        assert response.status_code == 200
        data = response.json()
        assert data["spotify_id"] == TEST_TRACK_ID
        assert data["name"] == "Effullmee"
        assert "Secret Dakota Ring" in data["artists"]


@pytest.mark.asyncio
async def test_live_api_album() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(f"/album/{TEST_ALBUM_ID}")
        assert response.status_code == 200
        data = response.json()
        assert data["spotify_id"] == TEST_ALBUM_ID
        assert data["name"] == "Do Not Leave Baggage All the Way"
        assert len(data["tracks"]) == 13


@pytest.mark.asyncio
async def test_live_api_download_lifecycle(test_track_model: TrackModel) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Trigger Track Download via API
        post_response = await client.post("/download/track", json=test_track_model.model_dump())
        assert post_response.status_code == 200
        job_id = post_response.json().get("job_id")
        assert job_id is not None

        # 2. Wait for background download to complete (max 30 seconds)
        manager = DownloadManager()
        completed = False
        for _ in range(60):
            job = manager.get_job(job_id)
            if job and job.status == DownloadStatus.COMPLETED:
                completed = True
                break
            await asyncio.sleep(0.5)

        assert completed, "Background download job did not reach COMPLETED status within timeout"

        # 3. Verify File Serving Endpoint
        file_response = await client.get(f"/download/{job_id}/file")
        assert file_response.status_code == 200
        assert file_response.headers.get("content-type") == "audio/mpeg"
        assert len(file_response.content) > 100_000
