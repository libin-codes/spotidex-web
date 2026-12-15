# syntax=docker/dockerfile:1

FROM python:3.14-slim-trixie AS base

FROM base AS builder

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project


FROM base AS runtime

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 spotidex \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin spotidex

WORKDIR /app

COPY --from=builder --chown=spotidex:spotidex /app/.venv /app/.venv
COPY --chown=spotidex:spotidex app ./app

RUN mkdir -p /data \
    && chown -R spotidex:spotidex /data \
    && chmod 1777 /tmp

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8000

USER spotidex

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["/app/.venv/bin/python", "-c", "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/health', timeout=3).read()"]

# Single-worker uvicorn as PID 1 (ADR-0002: single-node in-process orchestration).
# --no-proxy-headers leaves X-Forwarded-For handling solely to TRUSTED_PROXY_HOPS.
CMD ["sh", "-c", "exec /app/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port \"${PORT:-8000}\" --no-proxy-headers"]
