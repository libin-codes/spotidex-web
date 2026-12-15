import logging
import re
import time
from uuid import uuid4

from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from starlette.websockets import WebSocket

from app.errors import build_error_response
from app.logging import bind_job_id, bind_request_id, reset_job_id, reset_request_id
from app.security import is_websocket_origin_allowed

logger = logging.getLogger(__name__)

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def _extract_request_id(scope: Scope) -> str:
    for raw_name, raw_value in scope.get("headers", ()):
        if raw_name.lower() == b"x-request-id":
            try:
                candidate = raw_value.decode("ascii").strip()
            except UnicodeDecodeError:
                break
            if _SAFE_REQUEST_ID_RE.match(candidate):
                return candidate
            break
    return uuid4().hex


class RequestContextMiddleware:
    """Pure ASGI middleware binding request_id correlation and echoing X-Request-ID."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        scope_type = scope["type"]
        if scope_type not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        request_id = _extract_request_id(scope)
        scope.setdefault("state", {})["request_id"] = request_id

        req_token = bind_request_id(request_id)
        job_token = bind_job_id(None)
        started = time.monotonic()
        status_code: int | None = None

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(
                scope,
                receive,
                send_with_request_id if scope_type == "http" else send,
            )
        finally:
            if scope_type == "http" and status_code is not None:
                duration_ms = round((time.monotonic() - started) * 1000.0, 2)
                path = str(scope.get("path", ""))
                method = str(scope.get("method", ""))
                log_fn = logger.debug if path == "/health" else logger.info
                log_fn(
                    "HTTP %s %s -> %s (%.2fms)",
                    method,
                    path,
                    status_code,
                    duration_ms,
                    extra={
                        "http_method": method,
                        "http_path": path,
                        "status_code": status_code,
                        "duration_ms": duration_ms,
                    },
                )
            reset_job_id(job_token)
            reset_request_id(req_token)


class DynamicCORSMiddleware:
    """Enforces runtime HTTP CORS and WebSocket Origin allowlists from lifespan settings."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._cors_app: ASGIApp | None = None
        self._configured_origins: tuple[str, ...] | None = None

    async def _reject_websocket_origin(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        extensions = scope.get("extensions") or {}
        if "websocket.http.response" in extensions:
            request_id = (scope.get("state") or {}).get("request_id")
            headers = (
                {"X-Request-ID": request_id} if isinstance(request_id, str) and request_id else None
            )
            response = build_error_response(
                status_code=403,
                detail="Origin not allowed",
                code="origin_not_allowed",
                headers=headers,
            )
            websocket = WebSocket(scope, receive, send)
            await websocket.send_denial_response(response)
            return

        await send({"type": "websocket.close", "code": 1008, "reason": "Origin not allowed"})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        scope_type = scope["type"]
        fastapi_app = scope.get("app")
        settings = getattr(getattr(fastapi_app, "state", None), "settings", None)

        if scope_type == "websocket":
            if settings is not None:
                headers = Headers(scope=scope)
                origin = headers.get("origin")
                host = headers.get("host")
                if not is_websocket_origin_allowed(
                    origin,
                    allowed_origins=settings.cors_origins,
                    host=host,
                ):
                    logger.warning(
                        "Rejected WebSocket connection from disallowed Origin: %r",
                        origin,
                    )
                    await self._reject_websocket_origin(scope, receive, send)
                    return
            await self.app(scope, receive, send)
            return

        if scope_type != "http":
            await self.app(scope, receive, send)
            return

        origins = tuple(settings.cors_origins) if settings is not None else ()

        if not origins:
            await self.app(scope, receive, send)
            return

        if self._cors_app is None or self._configured_origins != origins:
            self._configured_origins = origins
            self._cors_app = CORSMiddleware(
                app=self.app,
                allow_origins=list(origins),
                allow_credentials=False,
                allow_methods=["GET", "POST", "DELETE", "HEAD", "OPTIONS"],
                allow_headers=["*"],
                expose_headers=["Content-Disposition", "X-Request-ID", "Retry-After"],
            )

        await self._cors_app(scope, receive, send)
