import logging
import math
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)

_STATUS_CODE_TO_ERROR_CODE: dict[int, str] = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    410: "artifact_expired",
    413: "payload_too_large",
    422: "validation_error",
    429: "rate_limit_exceeded",
    500: "internal_error",
    502: "upstream_error",
    503: "service_unavailable",
    504: "upstream_timeout",
}


class ErrorEnvelope(BaseModel):
    detail: str
    code: str
    retry_after: int | None = None


class AppError(Exception):
    """Base domain exception mapped deterministically to an HTTP error envelope."""

    status_code: int = 500
    code: str = "internal_error"
    default_detail: str = "An unexpected error occurred"

    def __init__(
        self,
        detail: str | None = None,
        *,
        code: str | None = None,
        status_code: int | None = None,
        retry_after: int | float | None = None,
    ) -> None:
        self.detail = detail if detail is not None else self.default_detail
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        self.retry_after: int | None = (
            max(1, math.ceil(retry_after)) if retry_after is not None else None
        )
        super().__init__(self.detail)


class BadRequestError(AppError):
    status_code = 400
    code = "bad_request"
    default_detail = "Bad request"


class ValidationDomainError(AppError):
    status_code = 422
    code = "validation_error"
    default_detail = "Validation error"


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"
    default_detail = "Resource not found"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"
    default_detail = "Resource state conflict"


class ArtifactExpiredError(AppError):
    status_code = 410
    code = "artifact_expired"
    default_detail = "Artifact has expired"


class RateLimitExceededError(AppError):
    status_code = 429
    code = "rate_limit_exceeded"
    default_detail = "Rate limit exceeded"


class UpstreamError(AppError):
    status_code = 502
    code = "upstream_error"
    default_detail = "Upstream service error"


class ServiceUnavailableError(AppError):
    status_code = 503
    code = "service_unavailable"
    default_detail = "Service temporarily unavailable"


class UpstreamTimeoutError(AppError):
    status_code = 504
    code = "upstream_timeout"
    default_detail = "Upstream request timed out"


def build_error_response(
    *,
    status_code: int,
    detail: str,
    code: str,
    retry_after: int | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    payload: dict[str, Any] = {"detail": detail, "code": code}
    response_headers = dict(headers) if headers else {}
    if retry_after is not None:
        payload["retry_after"] = retry_after
        response_headers["Retry-After"] = str(retry_after)
    return JSONResponse(status_code=status_code, content=payload, headers=response_headers)


def _format_validation_detail(exc: RequestValidationError) -> str:
    parts: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(segment) for segment in err.get("loc", ()) if segment != "body")
        msg = str(err.get("msg", "Invalid value"))
        parts.append(f"{loc}: {msg}" if loc else msg)
    if not parts:
        return "Invalid request parameters"
    return "; ".join(parts)


def _parse_retry_after_header(headers: dict[str, str] | None) -> int | None:
    if not headers:
        return None
    for key, value in headers.items():
        if key.lower() == "retry-after":
            try:
                parsed = int(float(value))
                return max(1, parsed)
            except ValueError:
                return None
    return None


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return build_error_response(
            status_code=exc.status_code,
            detail=exc.detail,
            code=exc.code,
            retry_after=exc.retry_after,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return build_error_response(
            status_code=422,
            detail=_format_validation_detail(exc),
            code="validation_error",
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else "Request failed"
        code = _STATUS_CODE_TO_ERROR_CODE.get(exc.status_code, "http_error")
        headers = dict(exc.headers) if exc.headers else None
        retry_after = _parse_retry_after_header(headers)
        return build_error_response(
            status_code=exc.status_code,
            detail=detail,
            code=code,
            retry_after=retry_after,
            headers=headers,
        )

    @app.exception_handler(Exception)
    async def handle_unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        extra: dict[str, Any] = {}
        if isinstance(request_id, str) and request_id:
            extra["request_id"] = request_id
        logger.exception("Unhandled server exception", exc_info=exc, extra=extra)
        headers: dict[str, str] = {}
        if isinstance(request_id, str) and request_id:
            headers["X-Request-ID"] = request_id
        return build_error_response(
            status_code=500,
            detail="Internal server error",
            code="internal_error",
            headers=headers or None,
        )
