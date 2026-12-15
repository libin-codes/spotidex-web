import asyncio
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.dependencies import ReadinessProbesDep, SettingsDep
from app.services.health import evaluate_readiness

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict[str, str]:
    """Liveness probe: confirms the API process is alive and serving requests."""
    return {"status": "ok"}


@router.get("/ready", response_model=None)
async def ready(
    settings: SettingsDep,
    probes: ReadinessProbesDep,
) -> dict[str, Any] | JSONResponse:
    """Readiness probe: checks ffmpeg, temp storage headroom, cache path, and Spotify config."""
    report = await asyncio.to_thread(evaluate_readiness, settings, probes)
    if report.ready:
        return {
            "status": "ok",
            "checks": report.checks,
        }

    failed_summary = ", ".join(report.failed_checks)
    return JSONResponse(
        status_code=503,
        content={
            "status": "degraded",
            "detail": f"Service not ready: {failed_summary}",
            "code": "service_not_ready",
            "checks": report.checks,
        },
    )
