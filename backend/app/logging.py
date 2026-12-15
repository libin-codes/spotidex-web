import json
import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from datetime import UTC, datetime
from typing import Any

from app.config import Settings

request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)
job_id_ctx: ContextVar[str | None] = ContextVar("job_id", default=None)

_STANDARD_RECORD_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "taskName",
        "thread",
        "threadName",
        "request_id",
        "job_id",
    }
)


def get_request_id() -> str | None:
    return request_id_ctx.get()


def get_job_id() -> str | None:
    return job_id_ctx.get()


def bind_request_id(request_id: str | None) -> Token[str | None]:
    return request_id_ctx.set(request_id)


def reset_request_id(token: Token[str | None]) -> None:
    request_id_ctx.reset(token)


def bind_job_id(job_id: str | None) -> Token[str | None]:
    return job_id_ctx.set(job_id)


def reset_job_id(token: Token[str | None]) -> None:
    job_id_ctx.reset(token)


@contextmanager
def log_context(
    *,
    request_id: str | None = None,
    job_id: str | None = None,
) -> Iterator[None]:
    req_token = bind_request_id(request_id) if request_id is not None else None
    job_token = bind_job_id(job_id) if job_id is not None else None
    try:
        yield
    finally:
        if job_token is not None:
            reset_job_id(job_token)
        if req_token is not None:
            reset_request_id(req_token)


class ContextFilter(logging.Filter):
    """Attaches request_id and job_id correlation fields onto every LogRecord."""

    def filter(self, record: logging.LogRecord) -> bool:
        if getattr(record, "request_id", None) is None:
            record.request_id = request_id_ctx.get()
        if getattr(record, "job_id", None) is None:
            record.job_id = job_id_ctx.get()
        return True


class JsonFormatter(logging.Formatter):
    """Single-line JSON log formatter for production observability."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", None),
        }
        job_id = getattr(record, "job_id", None)
        if job_id is not None:
            payload["job_id"] = job_id

        for key, value in record.__dict__.items():
            if key not in _STANDARD_RECORD_ATTRS and not key.startswith("_"):
                payload[key] = value

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        if record.stack_info:
            payload["stack_info"] = self.formatStack(record.stack_info)

        return json.dumps(payload, default=str)


class ReadableFormatter(logging.Formatter):
    """Human-readable structured formatter for local development."""

    def format(self, record: logging.LogRecord) -> str:
        timestamp = datetime.fromtimestamp(record.created, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        context_parts: list[str] = []
        request_id = getattr(record, "request_id", None)
        job_id = getattr(record, "job_id", None)
        if request_id:
            context_parts.append(f"request_id={request_id}")
        if job_id:
            context_parts.append(f"job_id={job_id}")
        context_str = f" [{' '.join(context_parts)}]" if context_parts else ""
        base = f"{timestamp} {record.levelname} [{record.name}]{context_str} {record.getMessage()}"
        if record.exc_info:
            return f"{base}\n{self.formatException(record.exc_info)}"
        return base


class _SpotidexStreamHandler(logging.StreamHandler[Any]):
    _spotidex_handler: bool = True


def configure_logging(settings: Settings) -> None:
    """Configure application logging idempotently without disturbing external test handlers."""
    formatter: logging.Formatter = (
        JsonFormatter() if settings.resolved_log_format == "json" else ReadableFormatter()
    )
    level = getattr(logging, settings.log_level, logging.INFO)

    root = logging.getLogger()
    root.setLevel(level)

    context_filter = ContextFilter()
    existing_handler: logging.Handler | None = None
    for handler in root.handlers:
        if getattr(handler, "_spotidex_handler", False):
            existing_handler = handler
            break

    if existing_handler is None:
        handler = _SpotidexStreamHandler(sys.stdout)
        handler.setFormatter(formatter)
        handler.addFilter(context_filter)
        root.addHandler(handler)
    else:
        existing_handler.setFormatter(formatter)

    for handler in root.handlers:
        if not any(isinstance(f, ContextFilter) for f in handler.filters):
            handler.addFilter(context_filter)
