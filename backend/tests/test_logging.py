import io
import json
import logging

import httpx
from fastapi import FastAPI

from app.config import Settings
from app.errors import register_exception_handlers
from app.logging import (
    ContextFilter,
    JsonFormatter,
    ReadableFormatter,
    bind_job_id,
    configure_logging,
    log_context,
    reset_job_id,
)
from app.middleware import RequestContextMiddleware


def _capture_logger(formatter: logging.Formatter) -> tuple[logging.Logger, io.StringIO]:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(formatter)
    handler.addFilter(ContextFilter())

    test_logger = logging.getLogger(f"test.logging.{id(stream)}")
    test_logger.handlers.clear()
    test_logger.setLevel(logging.DEBUG)
    test_logger.propagate = False
    test_logger.addHandler(handler)
    return test_logger, stream


def test_json_formatter_emits_structured_json_with_request_and_job_ids() -> None:
    test_logger, stream = _capture_logger(JsonFormatter())

    with log_context(request_id="req-123", job_id="job-456"):
        test_logger.info("Track Task completed")

    payload = json.loads(stream.getvalue().strip())
    assert payload["level"] == "INFO"
    assert payload["message"] == "Track Task completed"
    assert payload["request_id"] == "req-123"
    assert payload["job_id"] == "job-456"
    assert "timestamp" in payload
    assert "logger" in payload


def test_readable_formatter_includes_correlation_ids() -> None:
    test_logger, stream = _capture_logger(ReadableFormatter())

    with log_context(request_id="req-abc", job_id="job-xyz"):
        test_logger.warning("Retrying Track Task")

    line = stream.getvalue().strip()
    assert "WARNING" in line
    assert "request_id=req-abc" in line
    assert "job_id=job-xyz" in line
    assert "Retrying Track Task" in line


def test_configure_logging_switches_formatter_by_settings_and_is_idempotent() -> None:
    root = logging.getLogger()
    original_handlers = list(root.handlers)
    original_level = root.level
    try:
        prod_settings = Settings(_env_file=None, app_env="production", log_level="WARNING")  # type: ignore[call-arg]
        configure_logging(prod_settings)
        configure_logging(prod_settings)

        spotidex_handlers = [h for h in root.handlers if getattr(h, "_spotidex_handler", False)]
        assert len(spotidex_handlers) == 1
        assert isinstance(spotidex_handlers[0].formatter, JsonFormatter)
        assert root.level == logging.WARNING

        dev_settings = Settings(_env_file=None, app_env="development", log_level="INFO")  # type: ignore[call-arg]
        configure_logging(dev_settings)

        spotidex_handlers = [h for h in root.handlers if getattr(h, "_spotidex_handler", False)]
        assert len(spotidex_handlers) == 1
        assert isinstance(spotidex_handlers[0].formatter, ReadableFormatter)
        assert root.level == logging.INFO
    finally:
        root.handlers = original_handlers
        root.setLevel(original_level)


async def test_request_context_middleware_echoes_request_id_and_correlates_logs() -> None:
    app = FastAPI()
    register_exception_handlers(app)
    app.add_middleware(RequestContextMiddleware)

    route_logger, stream = _capture_logger(JsonFormatter())

    @app.get("/ping")
    async def ping() -> dict[str, str]:
        route_logger.info("Handling ping")
        return {"ok": "true"}

    @app.get("/jobs/{job_id}")
    async def job_route(job_id: str) -> dict[str, str]:
        token = bind_job_id(job_id)
        try:
            route_logger.info("Inspecting Download Job")
            return {"job_id": job_id}
        finally:
            reset_job_id(token)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Generated request ID when header absent
        res1 = await client.get("/ping")
        assert res1.status_code == 200
        req_id_1 = res1.headers.get("x-request-id")
        assert req_id_1 is not None and len(req_id_1) >= 8

        # 2. Echoes valid caller-supplied request ID and binds job_id
        res2 = await client.get(
            "/jobs/job-999",
            headers={"X-Request-ID": "caller-req-42"},
        )
        assert res2.status_code == 200
        assert res2.headers["x-request-id"] == "caller-req-42"

        # 3. Rejects unsafe request ID containing control chars / excessive length
        res3 = await client.get("/ping", headers={"X-Request-ID": "bad\rid"})
        assert res3.status_code == 200
        assert res3.headers["x-request-id"] != "bad\rid"

    lines = [json.loads(line) for line in stream.getvalue().strip().splitlines()]
    assert len(lines) == 3
    assert lines[0]["request_id"] == req_id_1
    assert "job_id" not in lines[0]

    assert lines[1]["request_id"] == "caller-req-42"
    assert lines[1]["job_id"] == "job-999"

    # job_id must not leak into subsequent request
    assert lines[2]["request_id"] == res3.headers["x-request-id"]
    assert "job_id" not in lines[2]


async def test_unhandled_error_preserves_request_id_header_and_log_correlation() -> None:
    app = FastAPI()
    register_exception_handlers(app)
    app.add_middleware(RequestContextMiddleware)

    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(ContextFilter())
    error_logger = logging.getLogger("app.errors")
    error_logger.addHandler(handler)
    prev_level = error_logger.level
    error_logger.setLevel(logging.ERROR)

    @app.get("/crash")
    async def crash() -> dict[str, str]:
        raise RuntimeError("unexpected failure")

    try:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.get("/crash", headers={"X-Request-ID": "crash-req-77"})

        assert res.status_code == 500
        assert res.headers["x-request-id"] == "crash-req-77"
        assert res.json() == {"detail": "Internal server error", "code": "internal_error"}

        logged = [json.loads(line) for line in stream.getvalue().strip().splitlines()]
        assert len(logged) == 1
        assert logged[0]["request_id"] == "crash-req-77"
        assert "exception" in logged[0]
    finally:
        error_logger.removeHandler(handler)
        error_logger.setLevel(prev_level)
