# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Everyday mobile users who want to save Spotify songs, playlists, and albums offline for free without friction, accounts, or ad traps. Used primarily one-handed on a phone in both bright daylight and low-light environments, with clean responsive adaptation on desktop browsers.

## Product Purpose

Let users search Spotify or paste any Spotify track, playlist, or album URL/URI, preview track metadata and cover art, select individual or all tracks in collections, and download properly tagged MP3s (single tracks) or ZIP archives (playlists and albums) with live per-track progress via WebSockets. Success means a first-time mobile visitor trusts Spotidex immediately and completes a search-or-paste-to-download flow effortlessly with one hand.

## Positioning

An honest, thoughtfully crafted, ad-free mobile-first music utility — standing apart from both sketchy, ad-laden free downloader sites and sterile, generic developer boilerplate. Immediate action on load with zero marketing barriers, transparent real-time WebSocket progress feedback, and properly tagged audio files with embedded cover artwork.

## Operating Context

Mobile browsers (iOS Safari, Android Chrome) used one-handed on the go or at rest, in daylight and at night, alongside desktop browsers. Equal mix of two core entry workflows: copying a Spotify share link and pasting it straight into Spotidex, or opening Spotidex directly to search by song, artist, playlist, or album across swipeable resource tabs — then downloading a single track or cherry-picking tracks from a playlist/album.

## Capabilities and Constraints

- **Stack (preserved):** React 19, TypeScript, Vite, Tailwind CSS v4, Base UI / shadcn primitives, TanStack Query v5, FastAPI backend.
- **Backend API untouched:** Redesign covers the frontend design system, component library, and responsive mobile/desktop layout ergonomics over existing endpoints (`GET /api/search`, `/api/track/{id}`, `/api/playlist/{id}`, `/api/album/{id}`, `POST /api/download/{track|playlist|album}`, `WS /api/download/{job_id}/status`, `GET /api/download/{job_id}/file`).
- **Real data only:** Track (`spotify_id`, `name`, `cover_url`, `artists`, `album_name`, `year`, `duration_seconds`), Playlist (`name`, `cover_url`, `creator`, `length`, `tracks`, `duration_seconds`), Album (`name`, `cover_url`, `artists`, `length`, `tracks`, `duration_seconds`), and DownloadJob (`status`, `total`, `completed`, `failed`, `overall_progress`, per-track `status`, `percent`, `error`).
- **Dual appearance required:** Must support both Light and Dark modes, defaulting to system preference with an accessible manual toggle.
- **No fabricated controls:** The backend does not expose audio preview playback, accounts, server-side download history, or bitrate selection — never add UI for nonexistent backend features.

## Brand Commitments

- Keep the **Spotidex** brand name.
- Keep the GitHub repository link (`https://github.com/libin-codes/spotidex-web`).
- Establish an independent **Spotidex** identity with a cozy iPhone-native feel and SF Pro typography, using a **Spotify-inspired green and soft-charcoal / warm-sage palette** across Light and Dark modes (per user direction); reference Spotify only in functional copy.

## Evidence on Hand

- Working FastAPI backend (`backend/app/`) and React frontend (`frontend/src/`) with live Spotify metadata lookup, WebSocket progress streaming, and MP3/ZIP delivery.
- Live cover art URLs and track/playlist/album metadata fetched from Spotify at runtime.
- `frontend/public/favicon.svg` is currently a Vite placeholder icon and `frontend/src/assets/` contains unused starter assets (`hero.png`, `react.svg`, `vite.svg`) that should not be preserved as brand assets.
- No testimonials, usage metrics, or speed/bitrate claims exist on hand — never fabricate commercial or performance claims.

## Product Principles

- **Immediate utility, zero gatekeeping:** Search and URL paste must be immediately reachable on arrival without marketing sections or distractions.
- **One-handed mobile ergonomics first:** Thumb-reachable primary controls, comfortable tap targets, clear track scannability, and effortless paste/search on phones — scaling cleanly to desktop without feeling stretched or hollow.
- **Earn trust through clarity and restraint:** Transparent states (idle, loading, search results, track selection, live per-track progress, completed, failed) with zero sketchy downloader clutter.
- **Let the music metadata breathe:** Cover art, track titles, artists, durations, and batch status are the core content; the interface should feel warm and intentional rather than generic boilerplate.
- **Comfortable day and night:** First-class Light and Dark themes respecting system preference with an easy manual toggle.

## Accessibility & Inclusion

- Touch targets sized for reliable one-handed mobile use (`>= 44px`), clear keyboard and focus states, WCAG-compliant contrast across both Light and Dark modes, and download status indicators that pair text/icons with color rather than relying on color alone.
