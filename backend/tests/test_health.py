from pathlib import Path

import httpx

from app.config import Settings
from app.main import create_app
from app.services.health import ReadinessProbes


def _healthy_settings(tmp_path: Path, **overrides: object) -> Settings:
    base: dict[str, object] = {
        "client_id": "test-client-id",
        "client_secret": "test-client-secret",
        "temp_dir": tmp_path / "tmp",
        "cache_db_path": tmp_path / "cache" / "cache.sqlite3",
        "min_free_disk_mb": 128,
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)  # type: ignore[arg-type]


async def test_health_returns_200_even_when_unconfigured(tmp_path: Path) -> None:
    settings = _healthy_settings(tmp_path, client_id="", client_secret="")
    app = create_app(
        settings=settings,
        readiness_probes=ReadinessProbes(
            ffmpeg_available=lambda: False,
            disk_free_bytes=lambda _path: 0,
        ),
    )

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert "x-request-id" in response.headers


async def test_ready_returns_200_when_all_dependencies_are_healthy(tmp_path: Path) -> None:
    settings = _healthy_settings(tmp_path)
    app = create_app(
        settings=settings,
        readiness_probes=ReadinessProbes(
            ffmpeg_available=lambda: True,
            disk_free_bytes=lambda _path: 512 * 1024 * 1024,
        ),
    )

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/ready")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["checks"]["ffmpeg"]["ok"] is True
    assert body["checks"]["temp_storage"]["ok"] is True
    assert body["checks"]["temp_storage"]["free_mb"] == 512
    assert body["checks"]["cache_path"]["ok"] is True
    assert body["checks"]["spotify_credentials"]["ok"] is True


async def test_ready_returns_503_when_spotify_credentials_missing(tmp_path: Path) -> None:
    settings = _healthy_settings(tmp_path, client_id="", client_secret="")
    app = create_app(
        settings=settings,
        readiness_probes=ReadinessProbes(
            ffmpeg_available=lambda: True,
            disk_free_bytes=lambda _path: 512 * 1024 * 1024,
        ),
    )

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["code"] == "service_not_ready"
    assert "spotify_credentials" in body["detail"]
    assert body["checks"]["spotify_credentials"]["ok"] is False
    assert body["checks"]["ffmpeg"]["ok"] is True
    assert body["checks"]["temp_storage"]["ok"] is True
    assert body["checks"]["cache_path"]["ok"] is True


async def test_ready_returns_503_when_ffmpeg_unavailable(tmp_path: Path) -> None:
    settings = _healthy_settings(tmp_path)
    app = create_app(
        settings=settings,
        readiness_probes=ReadinessProbes(
            ffmpeg_available=lambda: False,
            disk_free_bytes=lambda _path: 512 * 1024 * 1024,
        ),
    )

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["code"] == "service_not_ready"
    assert body["checks"]["ffmpeg"]["ok"] is False
    assert "ffmpeg" in body["detail"]


async def test_ready_returns_503_when_disk_headroom_below_floor(tmp_path: Path) -> None:
    settings = _healthy_settings(tmp_path, min_free_disk_mb=256)
    app = create_app(
        settings=settings,
        readiness_probes=ReadinessProbes(
            ffmpeg_available=lambda: True,
            disk_free_bytes=lambda _path: 64 * 1024 * 1024,
        ),
    )

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["code"] == "service_not_ready"
    assert body["checks"]["temp_storage"]["ok"] is False
    assert body["checks"]["temp_storage"]["free_mb"] == 64


async def test_ready_returns_503_when_cache_path_is_unwritable(tmp_path: Path) -> None:
    # Put a regular file where cache parent directory would be so mkdir fails cleanly
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("occupied")
    settings = _healthy_settings(tmp_path, cache_db_path=blocker / "cache.sqlite3")
    app = create_app(
        settings=settings,
        readiness_probes=ReadinessProbes(
            ffmpeg_available=lambda: True,
            disk_free_bytes=lambda _path: 512 * 1024 * 1024,
        ),
    )

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["code"] == "service_not_ready"
    assert body["checks"]["cache_path"]["ok"] is False
    assert "cache_path" in body["detail"]


async def test_ready_returns_503_when_temp_storage_is_unwritable(tmp_path: Path) -> None:
    blocker = tmp_path / "not-a-temp-dir"
    blocker.write_text("occupied")
    settings = _healthy_settings(tmp_path, temp_dir=blocker / "sub")
    app = create_app(
        settings=settings,
        readiness_probes=ReadinessProbes(
            ffmpeg_available=lambda: True,
            disk_free_bytes=lambda _path: 512 * 1024 * 1024,
        ),
    )

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["code"] == "service_not_ready"
    assert body["checks"]["temp_storage"]["ok"] is False
    assert "temp_storage" in body["detail"]
