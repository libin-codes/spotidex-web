---
status: accepted
---

# Single-node in-process orchestration behind repository seams

We run Download Job orchestration, the global Track Task worker pool, WebSocket pub/sub, and per-IP rate limiting in-process inside a single FastAPI backend replica, backed by a local SQLite (WAL mode) TTL cache and local temporary disk for ephemeral Artifacts. Rather than introducing Redis, a distributed task queue (Celery/ARQ), or object storage (S3/R2) upfront, we isolate job storage, pub/sub, caching, and rate limiting behind clean Python protocol interfaces so distributed backends can be swapped in later without rewriting orchestration or API code.

## Considered Options

- **Redis + ARQ/Celery workers + S3/R2 object storage**: Enables horizontal multi-replica scaling and zero-downtime rolling deploys for in-flight jobs, but adds significant infrastructure cost and operational complexity incompatible with zero-cost hosting.
- **Serverless functions (e.g., Vercel Python)**: Cannot host long-lived WebSockets, `ffmpeg` transcoding, or background Download Jobs cleanly.

## Consequences

- **Single-replica invariant**: Production deployments must run exactly one backend replica (disable horizontal autoscaling on PaaS hosts until the distributed seams are implemented), otherwise a `POST /download/*` and its subsequent `WS /status` or `GET /file` requests can land on different instances.
- Container restarts or scale-to-zero sleeps reset in-flight Download Jobs and sweep orphaned temp directories cleanly on startup; SQLite cache survives restarts when backed by a persistent volume and degrades cleanly to a fresh cache on ephemeral disks.
- Free-tier containers with low memory (e.g., 512 MiB) stay stable via conservative, env-tunable concurrency and disk-budget caps.
