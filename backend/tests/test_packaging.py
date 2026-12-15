import fnmatch
import json
import re
import struct
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import yaml

from app.config import Settings

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"

_ENV_LINE_RE = re.compile(r"^(?:#\s*)?([A-Z][A-Z0-9_]*)=")


def _extract_env_keys(path: Path) -> set[str]:
    keys: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        match = _ENV_LINE_RE.match(line.strip())
        if match is not None:
            keys.add(match.group(1))
    return keys


def _logical_dockerfile_lines(path: Path) -> list[str]:
    """Collapse backslash-continued Dockerfile lines into logical instructions."""
    logical: list[str] = []
    buffer = ""
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.endswith("\\"):
            buffer += stripped[:-1].rstrip() + " "
        else:
            buffer += stripped
            logical.append(buffer.strip())
            buffer = ""
    if buffer.strip():
        logical.append(buffer.strip())
    return logical


def test_backend_dockerfile_hardening_invariants() -> None:
    dockerfile = BACKEND_DIR / "Dockerfile"
    instructions = _logical_dockerfile_lines(dockerfile)
    joined = "\n".join(instructions)

    # Installs ffmpeg and syncs production-only locked dependencies at build time
    assert re.search(r"\bapt-get\b.*\binstall\b.*\bffmpeg\b", joined), (
        "backend/Dockerfile must install ffmpeg"
    )
    assert re.search(r"\buv\s+sync\b(?=.*--frozen)(?=.*--no-dev)", joined), (
        "backend/Dockerfile must run 'uv sync --frozen --no-dev' during build"
    )

    # Prepares writable /data mount point for optional persistent SQLite cache
    assert re.search(r"\bmkdir\b.*\s/data\b", joined), (
        "backend/Dockerfile must create /data for persistent SQLite cache volume mounts"
    )

    # Switches to a dedicated non-root user
    user_lines = [line for line in instructions if line.upper().startswith("USER ")]
    assert user_lines, "backend/Dockerfile must define a non-root USER"
    final_user = user_lines[-1].split(None, 1)[1].strip()
    assert final_user not in {"root", "0", "0:0"}, (
        f"backend/Dockerfile final USER must be non-root, got {final_user!r}"
    )

    # Defines a HEALTHCHECK targeting /health
    healthchecks = [line for line in instructions if line.upper().startswith("HEALTHCHECK ")]
    assert healthchecks, "backend/Dockerfile must define a HEALTHCHECK"
    assert "/health" in healthchecks[-1], "HEALTHCHECK must probe /health"
    assert "NONE" not in healthchecks[-1].upper()

    # Runs uvicorn directly from the synced venv with exec (never 'uv run' at runtime)
    runtime_cmds = [
        line
        for line in instructions
        if line.upper().startswith("CMD ") or line.upper().startswith("ENTRYPOINT ")
    ]
    assert runtime_cmds, "backend/Dockerfile must define CMD or ENTRYPOINT"
    final_cmd = runtime_cmds[-1]
    assert "/app/.venv/bin/uvicorn" in final_cmd, (
        "Runtime command must invoke /app/.venv/bin/uvicorn directly"
    )
    assert "exec /app/.venv/bin/uvicorn" in final_cmd, (
        "Runtime command must use exec so uvicorn runs as PID 1 for SIGTERM handling"
    )
    assert "uv run" not in final_cmd, "Runtime command must not invoke 'uv run'"
    assert "PORT" in final_cmd, "Runtime command must honor the PORT environment variable"


def test_backend_dockerignore_excludes_secrets_caches_and_tests() -> None:
    dockerignore = BACKEND_DIR / ".dockerignore"
    entries = {
        line.strip()
        for line in dockerignore.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    for required in (".venv", ".env", ".env.*", "tests/", ".pytest_cache/", "*.sqlite3*"):
        assert required in entries, f"{required!r} must be listed in backend/.dockerignore"


def test_backend_env_example_matches_settings_without_drift() -> None:
    env_example = BACKEND_DIR / ".env.example"
    assert env_example.is_file(), "backend/.env.example must exist"

    documented_keys = _extract_env_keys(env_example)
    settings_keys = {name.upper() for name in Settings.model_fields}
    allowed_container_keys = {"PORT"}

    missing = settings_keys - documented_keys
    unknown = documented_keys - settings_keys - allowed_container_keys
    assert not missing, f"Settings fields missing from backend/.env.example: {sorted(missing)}"
    assert not unknown, f"Unknown keys in backend/.env.example not in Settings: {sorted(unknown)}"

    # Active lines in backend/.env.example must parse cleanly through Settings
    parsed = Settings(_env_file=env_example)  # type: ignore[call-arg]
    assert parsed.audio_bitrate == "192"

    text = env_example.read_text(encoding="utf-8")
    assert "ADR-0002" in text
    assert "single-replica" in text.lower() or "single replica" in text.lower()
    assert "512" in text


def test_frontend_env_example_and_vercel_config() -> None:
    env_example = FRONTEND_DIR / ".env.example"
    assert env_example.is_file(), "frontend/.env.example must exist"
    keys = _extract_env_keys(env_example)
    assert "VITE_API_BASE_URL" in keys
    assert "VITE_PROXY_TARGET" in keys

    vercel_path = FRONTEND_DIR / "vercel.json"
    assert vercel_path.is_file(), "frontend/vercel.json must exist"
    vercel = json.loads(vercel_path.read_text(encoding="utf-8"))
    assert vercel["outputDirectory"] == "dist"
    assert "pnpm" in vercel["installCommand"]
    assert "pnpm" in vercel["buildCommand"]
    rewrites = vercel.get("rewrites", [])
    assert any(r.get("destination") == "/index.html" for r in rewrites)


def _vercel_source_matches(source: str, path: str) -> bool:
    if "(" in source:
        return re.fullmatch(source, path) is not None
    return source == path


def _resolve_vercel_headers(vercel: dict[str, Any], path: str) -> dict[str, str]:
    resolved: dict[str, str] = {}
    for rule in vercel.get("headers", []):
        if _vercel_source_matches(str(rule["source"]), path):
            for header in rule.get("headers", []):
                resolved[str(header["key"]).lower()] = str(header["value"])
    return resolved


def test_vercel_config_excludes_pwa_assets_and_sets_no_cache_headers() -> None:
    vercel = json.loads((FRONTEND_DIR / "vercel.json").read_text(encoding="utf-8"))

    spa_rewrites = [r for r in vercel.get("rewrites", []) if r.get("destination") == "/index.html"]
    assert len(spa_rewrites) == 1, "Expected a single SPA fallback rewrite to /index.html"
    spa_pattern = str(spa_rewrites[0]["source"])

    # Static and PWA root assets must bypass the SPA /index.html catch-all rewrite
    for excluded_path in (
        "/sw.js",
        "/manifest.webmanifest",
        "/offline.html",
        "/apple-touch-icon.png",
        "/icons/icon-192.png",
        "/icons/icon-512.png",
        "/icons/icon-maskable-512.png",
        "/assets/index-abc123.js",
        "/fonts/figtree-latin.woff2",
        "/favicon.svg",
        "/icons.svg",
    ):
        assert not _vercel_source_matches(spa_pattern, excluded_path), (
            f"Vercel SPA rewrite must exclude {excluded_path!r}"
        )

    # Normal application routes must still rewrite to /index.html
    for spa_path in (
        "/",
        "/foo",
        "/track/4cOdK2wGLETKBW3PvgPWqT",
        "/playlist/37i9dQZF1DXcBWIGoYBM5M",
        "/icons-demo",
    ):
        assert _vercel_source_matches(spa_pattern, spa_path), (
            f"Vercel SPA rewrite must match SPA route {spa_path!r}"
        )

    # Service worker and manifest must always revalidate (never cached immutably)
    sw_headers = _resolve_vercel_headers(vercel, "/sw.js")
    assert sw_headers.get("cache-control") == "no-cache"
    assert "immutable" not in sw_headers.get("cache-control", "")

    manifest_headers = _resolve_vercel_headers(vercel, "/manifest.webmanifest")
    assert manifest_headers.get("cache-control") == "no-cache"
    assert "immutable" not in manifest_headers.get("cache-control", "")
    assert "application/manifest+json" in manifest_headers.get("content-type", "")

    # Hashed Vite build assets remain immutably cached alongside security headers
    asset_headers = _resolve_vercel_headers(vercel, "/assets/index-abc123.js")
    assert asset_headers.get("cache-control") == "public, max-age=31536000, immutable"
    assert asset_headers.get("x-content-type-options") == "nosniff"


_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _read_png_dimensions(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert len(data) >= 24, f"{path} is too small to be a valid PNG"
    assert data[:8] == _PNG_MAGIC, f"{path} does not start with PNG magic bytes"
    chunk_len, chunk_type = struct.unpack(">I4s", data[8:16])
    assert chunk_len == 13 and chunk_type == b"IHDR", f"{path} missing valid IHDR chunk"
    width, height = struct.unpack(">II", data[16:24])
    return int(width), int(height)


class _TagCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag.lower(), {k.lower(): (v or "") for k, v in attrs}))


def test_pwa_root_assets_manifest_schema_and_png_dimensions() -> None:
    public_dir = FRONTEND_DIR / "public"
    required_files = (
        "manifest.webmanifest",
        "sw.js",
        "offline.html",
        "apple-touch-icon.png",
        "icons/icon-192.png",
        "icons/icon-512.png",
        "icons/icon-maskable-512.png",
    )
    for rel_path in required_files:
        file_path = public_dir / rel_path
        assert file_path.is_file(), f"Missing required PWA root asset: frontend/public/{rel_path}"
        assert file_path.stat().st_size > 0, f"PWA asset must be non-empty: {rel_path}"

    manifest = json.loads((public_dir / "manifest.webmanifest").read_text(encoding="utf-8"))
    assert manifest["name"] == "Spotidex"
    assert manifest["short_name"] == "Spotidex"
    description = manifest.get("description")
    assert isinstance(description, str) and len(description.strip()) > 10
    assert manifest["display"] == "standalone"
    assert manifest["start_url"] == "/"
    assert manifest["scope"] == "/"
    assert manifest["background_color"] == "#070b0a"
    assert manifest["theme_color"] == "#070b0a"

    icons = manifest.get("icons", [])
    assert isinstance(icons, list) and icons, "manifest.webmanifest must declare icons"
    declared_icons = {
        (icon.get("src"), icon.get("sizes"), icon.get("type"), icon.get("purpose"))
        for icon in icons
    }
    for required_icon in (
        ("/icons/icon-192.png", "192x192", "image/png", "any"),
        ("/icons/icon-512.png", "512x512", "image/png", "any"),
        ("/icons/icon-maskable-512.png", "512x512", "image/png", "maskable"),
    ):
        assert required_icon in declared_icons, (
            f"manifest.webmanifest missing required icon entry {required_icon!r}"
        )

    # Every icon declared in the manifest must be a real PNG with matching binary IHDR dimensions
    for icon in icons:
        src = str(icon["src"])
        assert src.startswith("/"), f"Manifest icon src must be root-relative: {src!r}"
        icon_path = public_dir / src.lstrip("/")
        assert icon_path.is_file(), f"Manifest references missing icon file: {src!r}"
        width, height = _read_png_dimensions(icon_path)
        assert f"{width}x{height}" == icon["sizes"], (
            f"Icon {src!r} binary IHDR dimensions {width}x{height} != declared {icon['sizes']!r}"
        )

    assert _read_png_dimensions(public_dir / "apple-touch-icon.png") == (180, 180)

    # Offline fallback must be self-contained (zero external stylesheet/script/image fetches)
    offline_parser = _TagCollector()
    offline_parser.feed((public_dir / "offline.html").read_text(encoding="utf-8"))
    assert not [attrs for tag, attrs in offline_parser.tags if tag == "link" and attrs.get("href")]
    assert not [attrs for tag, attrs in offline_parser.tags if tag == "script" and attrs.get("src")]
    assert not [attrs for tag, attrs in offline_parser.tags if tag == "img" and attrs.get("src")]


def test_frontend_index_html_links_pwa_manifest_and_apple_touch_icon() -> None:
    index_path = FRONTEND_DIR / "index.html"
    assert index_path.is_file(), "frontend/index.html must exist"

    parser = _TagCollector()
    parser.feed(index_path.read_text(encoding="utf-8"))

    links = [attrs for tag, attrs in parser.tags if tag == "link"]
    metas = [attrs for tag, attrs in parser.tags if tag == "meta"]

    assert any(
        link.get("rel") == "manifest" and link.get("href") == "/manifest.webmanifest"
        for link in links
    ), "frontend/index.html must link /manifest.webmanifest"

    assert any(
        link.get("rel") == "apple-touch-icon"
        and link.get("href") == "/apple-touch-icon.png"
        and link.get("sizes") == "180x180"
        for link in links
    ), "frontend/index.html must link 180x180 /apple-touch-icon.png"

    assert any(
        meta.get("name") == "viewport" and "viewport-fit=cover" in meta.get("content", "")
        for meta in metas
    ), "frontend/index.html viewport meta must include viewport-fit=cover"


def test_root_env_example_for_single_host_compose() -> None:
    env_example = REPO_ROOT / ".env.example"
    assert env_example.is_file(), "root .env.example must exist for docker-compose.prod.yml"
    keys = _extract_env_keys(env_example)
    for required in (
        "SITE_ADDRESS",
        "HTTP_PORT",
        "HTTPS_PORT",
        "CLIENT_ID",
        "CLIENT_SECRET",
        "CORS_ORIGINS",
        "TRUSTED_PROXY_HOPS",
    ):
        assert required in keys, f"{required!r} must be documented in root .env.example"


def _load_yaml(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_prod_compose_enforces_single_replica_caddy_and_persistent_cache() -> None:
    compose_path = REPO_ROOT / "docker-compose.prod.yml"
    assert compose_path.is_file(), "docker-compose.prod.yml must exist"
    compose = _load_yaml(compose_path)

    services = compose["services"]
    assert "backend" in services
    assert "caddy" in services

    backend = services["backend"]
    assert backend["deploy"]["replicas"] == 1, "ADR-0002 requires single backend replica"
    assert "ports" not in backend, "Production backend must stay internal behind Caddy"

    backend_env = backend["environment"]
    assert "production" in str(backend_env["APP_ENV"])
    assert "/data/" in str(backend_env["CACHE_DB_PATH"])
    assert "1" in str(backend_env["TRUSTED_PROXY_HOPS"])

    backend_volumes = [str(v) for v in backend["volumes"]]
    assert any(v.endswith(":/data") for v in backend_volumes), (
        "Backend must mount a persistent volume at /data for the SQLite cache"
    )
    named_volumes = compose.get("volumes", {})
    assert any(v.split(":", 1)[0] in named_volumes for v in backend_volumes if v.endswith(":/data"))

    caddy = services["caddy"]
    assert caddy["build"]["target"] == "production"
    assert caddy["depends_on"]["backend"]["condition"] == "service_healthy"
    caddy_volumes = [str(v) for v in caddy["volumes"]]
    assert any("/etc/caddy/Caddyfile" in v for v in caddy_volumes)
    caddy_ports = [str(p) for p in caddy["ports"]]
    assert any(p.endswith(":80") for p in caddy_ports)
    assert any(p.endswith(":443") for p in caddy_ports)


def test_caddyfile_strips_api_prefix_and_serves_spa() -> None:
    caddyfile_path = REPO_ROOT / "Caddyfile"
    assert caddyfile_path.is_file(), "Caddyfile must exist at repo root"
    text = caddyfile_path.read_text(encoding="utf-8")

    assert "handle_path /api/*" in text
    assert "reverse_proxy backend:8000" in text
    assert "root * /srv" in text
    assert "try_files {path} /index.html" in text
    assert "file_server" in text
    assert "trusted_proxies" in text


def _parse_caddy_path_matchers(text: str) -> dict[str, list[str]]:
    matchers: dict[str, list[str]] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.match(r"^(@[A-Za-z0-9_]+)\s+path\s+(.+)$", line)
        if match is not None:
            matchers[match.group(1)] = match.group(2).split()
    return matchers


def _caddy_matcher_matches(patterns: list[str], path: str) -> bool:
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns)


def test_caddyfile_sets_no_cache_on_pwa_entry_files_and_scopes_immutable_assets() -> None:
    text = (REPO_ROOT / "Caddyfile").read_text(encoding="utf-8")
    matchers = _parse_caddy_path_matchers(text)

    # Collect Cache-Control header rules bound to named matchers
    cache_control_rules: list[tuple[str, str]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.match(
            r'^header\s+(@[A-Za-z0-9_]+)\s+Cache-Control\s+"([^"]+)"$',
            line,
        )
        if match is not None:
            cache_control_rules.append((match.group(1), match.group(2)))

    assert cache_control_rules, "Caddyfile must configure matcher-scoped Cache-Control headers"

    def cache_controls_for(path: str) -> list[str]:
        return [
            value
            for matcher, value in cache_control_rules
            if matcher in matchers and _caddy_matcher_matches(matchers[matcher], path)
        ]

    # /sw.js and /manifest.webmanifest must revalidate and never receive immutable caching
    for pwa_path in ("/sw.js", "/manifest.webmanifest"):
        controls = cache_controls_for(pwa_path)
        assert controls == ["no-cache"], (
            f"Caddyfile must set Cache-Control 'no-cache' on {pwa_path!r}, got {controls!r}"
        )

    # /offline.html and /index.html must never receive immutable caching
    for non_immutable in ("/offline.html", "/index.html", "/"):
        assert not any("immutable" in c for c in cache_controls_for(non_immutable)), (
            f"Caddyfile must never apply immutable caching to {non_immutable!r}"
        )

    # Hashed static bundles and fonts keep immutable long-term caching
    for immutable_path in ("/assets/index-abc123.js", "/fonts/figtree-latin.woff2"):
        controls = cache_controls_for(immutable_path)
        assert any("immutable" in c for c in controls), (
            f"Caddyfile must keep immutable Cache-Control on {immutable_path!r}"
        )


def test_ci_workflow_runs_backend_and_frontend_quality_gates() -> None:
    ci_path = REPO_ROOT / ".github" / "workflows" / "ci.yml"
    assert ci_path.is_file(), ".github/workflows/ci.yml must exist"
    workflow = _load_yaml(ci_path)

    jobs = workflow["jobs"]
    assert "backend" in jobs
    assert "frontend" in jobs

    frontend = jobs["frontend"]
    steps = frontend["steps"]
    run_cmds = "\n".join(str(step.get("run", "")) for step in steps)
    assert "pnpm install --frozen-lockfile" in run_cmds
    assert "pnpm run test" in run_cmds
    assert "pnpm run build" in run_cmds
    assert any(str(step.get("with", {}).get("node-version", "")) == "24" for step in steps), (
        "Frontend CI job must use Node.js 24"
    )


def test_dev_compose_and_frontend_dockerfile_stay_compatible() -> None:
    dev_compose = _load_yaml(REPO_ROOT / "docker-compose.yml")
    backend_cmd = str(dev_compose["services"]["backend"]["command"])
    assert "/app/.venv/bin/uvicorn" in backend_cmd
    assert "uv run" not in backend_cmd

    frontend_build = dev_compose["services"]["frontend"]["build"]
    assert isinstance(frontend_build, dict)
    assert frontend_build["target"] == "dev"

    frontend_dockerfile = _logical_dockerfile_lines(FRONTEND_DIR / "Dockerfile")
    joined = "\n".join(frontend_dockerfile)
    assert re.search(r"AS\s+dev\b", joined)
    assert re.search(r"AS\s+production\b", joined)
    assert "caddy:2" in joined
    assert "pnpm run build" in joined


def test_deployment_guide_covers_dual_hosting_and_adrs() -> None:
    guide_path = REPO_ROOT / "docs" / "deployment.md"
    assert guide_path.is_file(), "docs/deployment.md must exist"
    text = guide_path.read_text(encoding="utf-8")

    for required_topic in (
        "ADR-0001",
        "ADR-0002",
        "Vercel",
        "Caddy",
        "docker-compose.prod.yml",
        "VITE_API_BASE_URL",
        "CORS_ORIGINS",
        "TRUSTED_PROXY_HOPS",
        "trusted_proxies",
        "512",
        "YTDLP_PROXY",
        "YTDLP_COOKIES_FILE",
        "YTDLP_PO_TOKEN",
        "/health",
        "/ready",
        "PWA",
        "/sw.js",
        "/manifest.webmanifest",
        "/offline.html",
        "no-cache",
    ):
        assert required_topic in text, f"docs/deployment.md must document {required_topic!r}"


def test_agents_md_reflects_current_architecture_and_conventions() -> None:
    agents_path = REPO_ROOT / "AGENTS.md"
    text = agents_path.read_text(encoding="utf-8")

    # Stale legacy claims must be removed
    for stale in (
        "Not yet scaffolded",
        "single-file FastAPI app",
        "spotdl wrapper",
        "No CI",
        "Zero try/except",
    ):
        assert stale not in text, f"AGENTS.md still contains stale claim: {stale!r}"

    # Accurate current architecture, tooling, and pointers must be present
    for expected in (
        "create_app",
        "CacheStore",
        "JobRepository",
        "EventBroker",
        "RateLimiter",
        "pnpm",
        "pnpm run test",
        "pnpm run generate:icons",
        "/sw.js",
        "/offline.html",
        "uv run pytest",
        "-m live",
        "ruff",
        "pyright",
        "GLOSSARY.md",
        "docs/adr/",
        "docs/deployment.md",
    ):
        assert expected in text, f"AGENTS.md must reference {expected!r}"
