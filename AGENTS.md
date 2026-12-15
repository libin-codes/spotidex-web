# spotidex — Agent Guide

Monorepo: FastAPI backend (`backend/`, Python 3.14 + `uv`) and React 19 + TypeScript + Vite 8 + Tailwind v4 + shadcn/ui frontend (`frontend/`, `pnpm`).

## Context Pointers

Read these before acting in their area:
- **`GLOSSARY.md`** — when naming domain concepts (`Track`, `Collection`, `Source Match`, `Download Job`, `Track Task`, `Artifact`). Follow `docs/agents/domain.md`.
- **`docs/adr/0001-ephemeral-artifacts-metadata-cache-only.md`** — before changing caching or Artifact storage (MP3/ZIP Artifacts stay strictly ephemeral; SQLite caches only Spotify metadata and Source Matches).
- **`docs/adr/0002-single-node-orchestration-with-seams.md`** — before changing orchestration, concurrency, rate limiting, or scaling (single-replica invariant behind `CacheStore`, `JobRepository`, `EventBroker`, `RateLimiter` protocols).
- **`docs/deployment.md`** — when editing Dockerfiles, `Caddyfile`, `frontend/vercel.json`, Compose files, `.env.example`, or PWA/hosting headers (single-host VPS + Caddy and split-origin Vercel + Docker PaaS).
- **`PRODUCT.md`** — before adding UI controls or changing user-facing scope.
- **`docs/agents/issue-tracker.md`** & **`docs/agents/triage-labels.md`** — when filing, triaging, or reading GitHub issues (`gh` CLI on `libin-codes/spotidex-web`).

## Backend (`backend/`)

Use `uv` (`uv sync`, `uv add`, `uv run`) for all Python tasks; target Python `3.14` (`.python-version`).

### Commands

```bash
cd backend && uv run uvicorn app.main:app --reload   # Dev server (:8000, /docs, /health, /ready)
cd backend && uv run pytest -v                       # Default offline suite (zero network; addopts = "-m 'not live'")
cd backend && uv run pytest -m live -v               # Opt-in live Spotify/YouTube smoke suite (needs backend/.env creds)
cd backend && uv run ruff check . && uv run ruff format --check . && uv run pyright
```

CI (`.github/workflows/ci.yml`) runs `ruff check`, `ruff format --check`, `pyright`, and offline `pytest` on every push/PR.

### Architecture & Seams

- **App factory & lifespan (`app/main.py`)**: `create_app()` wires configuration, structured logging, startup orphan temp-dir sweep, SQLite WAL cache, async `httpx` Spotify client, fair worker pool, and graceful `SIGTERM` shutdown via `app.state` + `app/dependencies.py`. Keep zero import-time IO or module-level service singletons.
- **Configuration (`app/config.py`)**: Typed `pydantic-settings` `Settings` with free-tier-safe defaults. Every setting is mirrored in `backend/.env.example` (drift is caught by `tests/test_packaging.py`).
- **Routers (`app/api/`)**: `health.py` (`/health`, `/ready`), `spotify.py` (`/track/{id}`, `/search`, `/search/tracks`, `/playlist/{id}`, `/album/{id}`), `download.py` (ID-driven `POST /download/{track|playlist|album}`, `GET/DELETE /download/{job_id}`, `WS /download/{job_id}/status`, `HEAD/GET /download/{job_id}/file`). Routes intentionally omit an `/api` prefix; Vite dev proxy and production `Caddyfile` strip `/api` before forwarding.
- **Services (`app/services/`)**:
  - `spotify.py` — async `httpx` client with single-flight OAuth refresh and Collection pagination up to `MAX_COLLECTION_BROWSE_TRACKS`.
  - `cache.py` — `CacheStore` protocol + `SQLiteCacheStore` (WAL mode, TTL + bounded eviction).
  - `source_matcher.py` & `downloader.py` — thread-safe duration/similarity-scored YouTube Source Matcher, isolated per-track temp subdirs, `yt-dlp`/`ffmpeg` transcoding (default 192kbps), allowlisted cover-art fetch, complete ID3 tagging (`mutagen`).
  - `download_manager.py`, `worker_pool.py`, `job_store.py`, `event_broker.py`, `cleanup.py` — global bounded fair Track Task worker pool, `JobRepository` + tombstone RAM eviction, multi-subscriber `EventBroker` with WS snapshots/heartbeats, abandonment auto-cancel, and transfer-safe refcounted Artifact cleanup (`HEAD` is strictly read-only; `GET` refreshes TTL).
  - `rate_limiter.py`, `health.py`, plus `errors.py` (`AppError` → `{detail, code, retry_after}`), `middleware.py` (`X-Request-ID`, dynamic CORS/WS `Origin`), `security.py` (`TRUSTED_PROXY_HOPS` IP extraction), `logging.py`.
- **Test injection seams**: Inject external boundaries directly into `create_app()` (`spotify_transport`, `cover_art_transport`, `source_matcher`, `track_downloader`, `readiness_probes`, `disk_probe`, `clock`, or protocol fakes for `CacheStore`, `JobRepository`, `EventBroker`, `RateLimiter`) rather than mocking internal helpers.

## Frontend (`frontend/`)

Use `pnpm` inside `frontend/` (`pnpm-lock.yaml` is canonical).

```bash
cd frontend && pnpm install --frozen-lockfile
cd frontend && pnpm run dev             # Vite dev server (:5173, proxies /api -> VITE_PROXY_TARGET)
cd frontend && pnpm run test            # Offline Vitest suite (jsdom: PWA SW/update lifecycle, theme-color, icons)
cd frontend && pnpm run build           # tsc -b && vite build (stamps content hash into dist/sw.js)
cd frontend && pnpm run generate:icons  # Regenerate deterministic PNG PWA icons from public/favicon.svg
cd frontend && pnpm run lint            # ESLint (note: pre-existing react-refresh warnings in generated src/components/ui/*)
```

CI runs `pnpm run build` and `pnpm run test` on every push/PR.

- API layer lives in `frontend/src/api/` (`client.ts`, `websocket.ts`, `types.ts`, `parse-url.ts`). Download endpoints submit Spotify IDs only (never client-supplied Track metadata).
- `VITE_API_BASE_URL` defaults to `/api` (same-origin); setting an absolute `https://...` origin automatically derives `wss://` for WebSockets and Artifact download URLs.
- **PWA shell & ADR-0001 pass-through**: `public/sw.js` precaches only `/offline.html` for failed top-level navigations and leaves `/api/*`, WebSockets, and ephemeral MP3/ZIP Artifacts untouched; `src/hooks/use-pwa-update.ts` defers reload prompts while a Download Job is active. Keep `/sw.js` and `/manifest.webmanifest` on `Cache-Control: no-cache` and excluded from SPA rewrites (see `docs/deployment.md`).

## Containers & Operations

- **Local dev stack**: `docker compose up --build` (`docker-compose.yml`, hot reload on `:5173` / `:8000`).
- **Single-host production stack**: `docker compose -f docker-compose.prod.yml up -d --build` (`Caddyfile` + multi-stage `frontend/Dockerfile` + hardened non-root `backend/Dockerfile` + persistent `spotidex_cache:/data` volume).
- **Backend image invariants**: Non-root user `spotidex`, bundles `ffmpeg`, executes `/app/.venv/bin/uvicorn` directly via `exec` (single worker, honors `PORT`), built-in `/health` `HEALTHCHECK`. Never invoke `uv run` at container runtime or scale backend replicas above 1.
