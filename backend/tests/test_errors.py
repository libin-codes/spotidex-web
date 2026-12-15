import httpx
import pytest
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app.errors import (
    AppError,
    ArtifactExpiredError,
    BadRequestError,
    ConflictError,
    NotFoundError,
    RateLimitExceededError,
    ServiceUnavailableError,
    UpstreamError,
    UpstreamTimeoutError,
    ValidationDomainError,
    register_exception_handlers,
)


class _SamplePayload(BaseModel):
    count: int


def _build_error_test_app() -> FastAPI:
    test_app = FastAPI()
    register_exception_handlers(test_app)

    @test_app.get("/domain/{kind}")
    async def trigger_domain(kind: str) -> dict[str, str]:
        mapping: dict[str, AppError] = {
            "400": BadRequestError("Invalid Spotify ID"),
            "422": ValidationDomainError("Selection exceeds Track limit"),
            "404": NotFoundError("Download Job not found"),
            "409": ConflictError("Download Job is not completed"),
            "410": ArtifactExpiredError("Artifact has expired"),
            "429": RateLimitExceededError("Too many requests", retry_after=30),
            "502": UpstreamError("Spotify returned an invalid response"),
            "503": ServiceUnavailableError("Server at capacity", retry_after=15),
            "503-no-retry": ServiceUnavailableError("Spotify credentials not configured"),
            "504": UpstreamTimeoutError("Spotify request timed out"),
        }
        raise mapping[kind]

    @test_app.post("/validate")
    async def trigger_validation(payload: _SamplePayload) -> dict[str, int]:
        return {"count": payload.count}

    @test_app.get("/http-exc")
    async def trigger_http_exc() -> dict[str, str]:
        raise HTTPException(
            status_code=429,
            detail="Slow down",
            headers={"Retry-After": "12"},
        )

    @test_app.get("/boom")
    async def trigger_unhandled() -> dict[str, str]:
        raise RuntimeError("sensitive internal detail: token=secret123")

    return test_app


@pytest.mark.parametrize(
    ("kind", "expected_status", "expected_code", "expected_detail", "expected_retry"),
    [
        ("400", 400, "bad_request", "Invalid Spotify ID", None),
        ("422", 422, "validation_error", "Selection exceeds Track limit", None),
        ("404", 404, "not_found", "Download Job not found", None),
        ("409", 409, "conflict", "Download Job is not completed", None),
        ("410", 410, "artifact_expired", "Artifact has expired", None),
        ("429", 429, "rate_limit_exceeded", "Too many requests", 30),
        ("502", 502, "upstream_error", "Spotify returned an invalid response", None),
        ("503", 503, "service_unavailable", "Server at capacity", 15),
        ("503-no-retry", 503, "service_unavailable", "Spotify credentials not configured", None),
        ("504", 504, "upstream_timeout", "Spotify request timed out", None),
    ],
)
async def test_domain_errors_map_to_structured_http_responses(
    kind: str,
    expected_status: int,
    expected_code: str,
    expected_detail: str,
    expected_retry: int | None,
) -> None:
    app = _build_error_test_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(f"/domain/{kind}")

    assert response.status_code == expected_status
    body = response.json()
    assert body["detail"] == expected_detail
    assert body["code"] == expected_code
    if expected_retry is not None:
        assert body["retry_after"] == expected_retry
        assert response.headers["retry-after"] == str(expected_retry)
    else:
        assert "retry_after" not in body
        assert "retry-after" not in response.headers


async def test_request_validation_error_returns_structured_422_envelope() -> None:
    app = _build_error_test_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/validate", json={"count": "not-an-int"})

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert isinstance(body["detail"], str)
    assert "count" in body["detail"]
    assert "retry_after" not in body


async def test_unknown_route_and_wrong_method_return_structured_errors() -> None:
    app = _build_error_test_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        missing = await client.get("/does-not-exist")
        wrong_method = await client.delete("/validate")

    assert missing.status_code == 404
    assert missing.json() == {"detail": "Not Found", "code": "not_found"}

    assert wrong_method.status_code == 405
    assert wrong_method.json() == {"detail": "Method Not Allowed", "code": "method_not_allowed"}


async def test_http_exception_preserves_retry_after_header_and_body() -> None:
    app = _build_error_test_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/http-exc")

    assert response.status_code == 429
    assert response.headers["retry-after"] == "12"
    assert response.json() == {
        "detail": "Slow down",
        "code": "rate_limit_exceeded",
        "retry_after": 12,
    }


async def test_unhandled_exception_returns_500_without_leaking_internals() -> None:
    app = _build_error_test_app()
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/boom")

    assert response.status_code == 500
    assert response.json() == {
        "detail": "Internal server error",
        "code": "internal_error",
    }
    assert "secret123" not in response.text
    assert "Traceback" not in response.text
    assert "RuntimeError" not in response.text
