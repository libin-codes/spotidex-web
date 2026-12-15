---
status: accepted
---

# Keep Artifacts ephemeral and cache only metadata and Source Matches

We cache Spotify metadata (Tracks, Collections, search results) and Spotify-to-YouTube Source Matches in a local TTL cache across requests and restarts, but we deliberately never cache transcoded MP3 or ZIP Artifacts across Download Jobs. Every Artifact is created inside a per-job temporary directory and deleted once its post-completion TTL expires and all active transfers finish.

## Considered Options

- **Full audio caching (LRU disk cache of MP3s keyed by Spotify ID)**: Eliminates repeat YouTube downloads and `ffmpeg` transcoding for popular Tracks, but grows disk footprint substantially and creates a long-lived store of copyrighted audio files on the server.
- **Zero caching**: Simplest storage model, but hits Spotify rate limits quickly under public traffic and repeats identical YouTube Music lookups on retries and popular songs.

## Consequences

- Popular Tracks re-run YouTube audio download and `ffmpeg` transcoding for each Download Job, trading higher CPU and egress per repeat request for minimal disk usage and a strictly ephemeral legal/operational posture.
- Cache misses on cold starts or ephemeral free-tier filesystems only impact Spotify/YouTube lookup latency, never correctness.
