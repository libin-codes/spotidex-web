# Production Deployment Guide

Spotidex supports two zero-cost / low-cost production topologies from the same hardened backend image (`backend/Dockerfile`):

1. **Single-host VPS (Docker Compose + Caddy)** — one host serves the built frontend static bundle and reverse-proxies `/api/*` (HTTP + WebSockets) to the backend with automatic HTTPS and a persistent SQLite cache volume.
2. **Split-origin hosting (Vercel + single-replica Docker PaaS)** — Vercel hosts the static Vite frontend while a Docker PaaS (Render, Railway, Fly.io) runs the backend container.

---

## Non-Negotiable Architectural Invariants

Read before configuring any host or orchestrator:

- **Single-replica backend invariant ([ADR-0002](adr/0002-single-node-orchestration-with-seams.md))**: Run **exactly one** backend replica and **one** Uvicorn worker process. Download Job state, WebSocket pub/sub, the fair Track Task worker pool, and per-IP rate limiting live in-process behind protocol seams (`CacheStore`, `JobRepository`, `EventBroker`, `RateLimiter`). Disable horizontal autoscaling on PaaS hosts until distributed implementations are plugged in; running multiple replicas causes `POST /download/*`, `WS /download/{job_id}/status`, and `GET /download/{job_id}/file` requests to land on different instances.
- **Ephemeral Artifacts, cached metadata only ([ADR-0001](adr/0001-ephemeral-artifacts-metadata-cache-only.md))**: Completed MP3 and ZIP Artifacts live strictly in per-job temporary directories under `/tmp` (or `TEMP_DIR`) and are deleted once `ARTIFACT_TTL_SECONDS` expires and active transfers finish. Only Spotify metadata (Tracks, Collections, search results) and Spotify-to-YouTube Source Matches are stored in the SQLite WAL cache.
- **PWA hosting & pass-through invariants ([ADR-0001](adr/0001-ephemeral-artifacts-metadata-cache-only.md))**: Both `Caddyfile` and `frontend/vercel.json` must serve PWA root assets (`/manifest.webmanifest`, `/sw.js`, `/offline.html`, `/apple-touch-icon.png`, `/icons/*`) directly without SPA `/index.html` fallback rewrites and return `Cache-Control: no-cache` on `/sw.js` and `/manifest.webmanifest` (keeping `immutable` caching strictly on hashed `/assets/*` and `/fonts/*`). The service worker precaches only `/offline.html` for failed top-level navigations and passes all `/api/*` requests, WebSocket upgrades, and ephemeral MP3/ZIP Artifact downloads straight through to the network.

---

## Container Runtime (`backend/Dockerfile`)

- Multi-stage Python 3.14 build (`uv sync --frozen --no-dev`; `uv` is not present or invoked at runtime).
- Bundles `ffmpeg` for audio transcoding.
- Runs as non-root user `spotidex` (`uid=10001`) executing `/app/.venv/bin/uvicorn` directly via `exec` so PID 1 receives `SIGTERM` cleanly for graceful Download Job cancellation and temp-directory cleanup.
- Honors `${PORT:-8000}` for PaaS compatibility.
- Includes a built-in `HEALTHCHECK` probing `GET /health` using Python's standard library.
- Pre-creates `/data` owned by `spotidex:spotidex` for optional persistent SQLite cache volume mounts while keeping `/tmp` writable for ephemeral Artifacts and ephemeral-disk cache fallback.

---

## Option 1: Single-Host VPS (Docker Compose + Caddy)

Best for Oracle Cloud Always Free, Hetzner, DigitalOcean, or any Linux VPS with Docker Engine + Compose v2.

### 1. Configure environment

Copy the root template and fill in your domain and Spotify Developer credentials:

```bash
cp .env.example .env
```

Key values in `.env`:

```env
SITE_ADDRESS=spotidex.example.com
HTTP_PORT=80
HTTPS_PORT=443

CLIENT_ID=your_spotify_client_id
CLIENT_SECRET=your_spotify_client_secret

APP_ENV=production
CORS_ORIGINS=https://spotidex.example.com
TRUSTED_PROXY_HOPS=1
```

Notes:
- Point DNS `A` / `AAAA` records for `SITE_ADDRESS` at the VPS before starting; Caddy automatically provisions and renews Let's Encrypt TLS certificates on ports 80/443.
- For local HTTP smoke testing without a domain, leave `SITE_ADDRESS=:80` and `CORS_ORIGINS=` (when `APP_ENV=production` and `CORS_ORIGINS` is unset or empty, the backend defaults to strict same-origin `Host` matching on WebSocket handshakes and blocks all cross-origin browsers).
- If you place an upstream CDN/proxy (e.g., Cloudflare proxied DNS) in front of Caddy, set `TRUSTED_PROXY_HOPS=2` **and** configure Caddy's global options block with `servers { trusted_proxies static <UPSTREAM_CDN_CIDRS> }` in `Caddyfile` (otherwise Caddy discards untrusted upstream `X-Forwarded-For` headers by default, leaving only the CDN edge IP).

### 2. Start the stack

```bash
docker compose -f docker-compose.prod.yml up -d --build
```

What `docker-compose.prod.yml` and `Caddyfile` wire up:
- **`caddy`** builds `frontend/Dockerfile` (`target: production`), serves PWA root assets directly from `/srv` without `/index.html` fallback and the built Vite SPA via `try_files`, compresses responses (`zstd`/`gzip`), sets `Cache-Control: no-cache` on `/sw.js` and `/manifest.webmanifest` (keeping `immutable` caching scoped to `/assets/*` and `/fonts/*`), and uses `handle_path /api/*` to strip `/api` and reverse-proxy HTTP + WebSocket upgrades (`flush_interval -1`) to `backend:8000`.
- **`backend`** stays internal to the Compose network (not published directly to the host), enforces `deploy.replicas: 1`, mounts the named `spotidex_cache` volume at `/data` with `CACHE_DB_PATH=/data/spotidex_cache.db`, and starts `caddy` only after `backend` passes its `/health` check.

### 3. Multi-GB VPS tuning profile (optional)

On a 2–4 GiB VPS with abundant disk, add these overrides to `.env` (or `backend/.env`) to raise throughput above the conservative 512 MiB defaults:

```env
MAX_GLOBAL_CONCURRENT_TRACKS=8
MAX_PER_JOB_CONCURRENT_TRACKS=4
MAX_ACTIVE_JOBS=25
MAX_ACTIVE_JOBS_PER_IP=2
MAX_TRACKS_PER_JOB=50
MAX_TEMP_DISK_MB=4096
MIN_FREE_DISK_MB=512
AUDIO_BITRATE=192
```

---

## Option 2: Split-Origin Hosting (Vercel + Docker PaaS)

Best for zero-cost / managed hosting without operating a VPS. Do **not** deploy the backend to Vercel Python serverless functions (incompatible with long-lived WebSockets, `ffmpeg`, and background Track Tasks).

### 1. Deploy the backend (Render, Railway, Fly.io, etc.)

- **Source / Root Directory**: `backend` (using `backend/Dockerfile`).
- **Instances / Scaling**: **Exactly 1 replica**, horizontal autoscaling **disabled** (ADR-0002).
- **Port**: Automatically reads `PORT` injected by the platform (defaults to `8000`).
- **Health checks**:
  - Liveness: `GET /health` → HTTP `200` (`{"status": "ok"}`).
  - Readiness: `GET /ready` → HTTP `200` when `ffmpeg`, writable temp storage above `MIN_FREE_DISK_MB`, writable SQLite cache path, and Spotify credentials are all healthy (returns HTTP `503` degraded otherwise).
- **Storage**: Leave `CACHE_DB_PATH` unset on ephemeral disks (automatically writes to `/tmp/spotidex-cache/cache.sqlite3` and starts cleanly on cold boots). If your PaaS provides a persistent disk, mount it at `/data` and set `CACHE_DB_PATH=/data/spotidex_cache.db`.

#### 512 MiB Low-Memory Tuning Profile (recommended for free PaaS tiers)

Configure these environment variables on your Docker PaaS backend service (see `backend/.env.example` for every setting):

```env
APP_ENV=production
CLIENT_ID=your_spotify_client_id
CLIENT_SECRET=your_spotify_client_secret

# Exact Vercel frontend origin(s) — wildcard '*' is rejected in production
CORS_ORIGINS=https://your-app.vercel.app
# Match your PaaS edge proxy count (1 for Render/Fly.io/Railway single router)
TRUSTED_PROXY_HOPS=1

# Tight concurrency & temp-disk caps to keep ffmpeg memory/disk inside 512 MiB
MAX_GLOBAL_CONCURRENT_TRACKS=2
MAX_PER_JOB_CONCURRENT_TRACKS=2
MAX_ACTIVE_JOBS=5
MAX_ACTIVE_JOBS_PER_IP=1
MAX_TRACKS_PER_JOB=30
MAX_TEMP_DISK_MB=384
MIN_FREE_DISK_MB=64
AUDIO_BITRATE=192
```

### 2. Deploy the frontend on Vercel

- **Root Directory**: `frontend` (`frontend/vercel.json` configures `pnpm install --frozen-lockfile`, `pnpm run build`, `dist`, SPA rewrites excluding PWA root assets `manifest.webmanifest`, `sw.js`, `offline.html`, `apple-touch-icon.png`, and `icons/`, `Cache-Control: no-cache` on `/sw.js` and `/manifest.webmanifest`, `Content-Type: application/manifest+json` on `/manifest.webmanifest`, and immutable caching strictly on `/assets/*`).
- **Environment Variable** (see `frontend/.env.example`):

```env
VITE_API_BASE_URL=https://your-backend-host.example.com
```

`frontend/src/api/client.ts` automatically strips trailing slashes, derives `wss://` from `https://` for `WS /download/{job_id}/status`, and targets `${VITE_API_BASE_URL}/download/{job_id}/file` for MP3/ZIP Artifact downloads.

---

## Cloud IP YouTube Anti-Bot Mitigation

Datacenter IP ranges occasionally trigger YouTube anti-bot challenges during audio extraction. Configure any combination of these optional `yt-dlp` hooks on the backend without code changes:

| Variable | Purpose |
|---|---|
| `YTDLP_PROXY` | HTTP(S) or SOCKS4/5 proxy URL (e.g., `http://user:pass@host:8080`) |
| `YTDLP_COOKIES_FILE` | Path to a Netscape-format cookies file mounted read-only (e.g., `/run/secrets/youtube-cookies.txt`) |
| `YTDLP_PO_TOKEN` | YouTube PO token passed to the extractor (e.g., `web+...`) |
| `YTDLP_EXTRACTOR_ARGS` | Custom `yt-dlp` extractor arguments (e.g., `youtube:player_client=web,mweb`) |

---

## Post-Deploy Verification Checklist

1. **Liveness**: `curl -fsS https://<api-or-site>/api/health` (or `/health` directly on split-origin) returns `{"status":"ok"}`.
2. **Readiness**: `curl -fsS https://<api-or-site>/api/ready` returns HTTP `200` with `"ok": true` for `ffmpeg`, `temp_storage`, `cache_path`, and `spotify_credentials`.
3. **Origin & WebSocket enforcement**: Confirm your frontend loads, searches Spotify, and receives live WebSocket progress frames without `403 origin_not_allowed`, while requests from an unlisted `Origin` are rejected.
4. **Rate-limit IP resolution**: Confirm structured JSON logs record distinct client IPs (not the reverse proxy's internal IP) when `TRUSTED_PROXY_HOPS` is set.
5. **Graceful restart**: Restart the container (`docker compose -f docker-compose.prod.yml restart backend`) and verify clean `SIGTERM` shutdown logging and preserved SQLite cache under `/data`.
6. **PWA headers & installability**: Confirm `curl -fsSI https://<site>/sw.js` and `curl -fsSI https://<site>/manifest.webmanifest` return HTTP `200` with `Cache-Control: no-cache` (never `immutable`) and `Content-Type: application/manifest+json` on `/manifest.webmanifest`.
