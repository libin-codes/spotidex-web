import ipaddress
from collections.abc import Sequence
from urllib.parse import urlparse

from starlette.requests import HTTPConnection


def _parse_canonical_ip(raw: str) -> str | None:
    """Parse and canonicalize an IPv4/IPv6 literal, stripping optional brackets or port."""
    candidate = raw.strip()
    if not candidate:
        return None

    host = candidate
    if candidate.startswith("["):
        end_bracket = candidate.find("]")
        if end_bracket == -1:
            return None
        host = candidate[1:end_bracket]
        remainder = candidate[end_bracket + 1 :]
        if remainder and (not remainder.startswith(":") or not remainder[1:].isdigit()):
            return None
    elif candidate.count(":") == 1:
        possible_host, possible_port = candidate.rsplit(":", 1)
        if possible_port.isdigit():
            host = possible_host

    try:
        parsed = ipaddress.ip_address(host)
    except ValueError:
        return None

    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        return str(parsed.ipv4_mapped)
    return str(parsed)


def _normalize_peer_host(connection: HTTPConnection) -> str:
    client = connection.client
    if client is None or not client.host:
        return "unknown"
    canonical = _parse_canonical_ip(client.host)
    return canonical if canonical is not None else client.host.strip()


def extract_client_ip(connection: HTTPConnection, *, trusted_proxy_hops: int = 0) -> str:
    """Extract a spoof-resistant client IP honoring exactly ``trusted_proxy_hops`` proxies."""
    peer = _normalize_peer_host(connection)
    if trusted_proxy_hops <= 0:
        return peer

    xff_headers = connection.headers.getlist("x-forwarded-for")
    if not xff_headers:
        return peer

    entries = [part.strip() for header in xff_headers for part in header.split(",") if part.strip()]
    if len(entries) < trusted_proxy_hops:
        return peer

    target = entries[-trusted_proxy_hops]
    canonical = _parse_canonical_ip(target)
    return canonical if canonical is not None else peer


def normalize_origin(raw: str) -> str | None:
    """Validate and canonicalize an HTTP(S) Origin header (``scheme://host[:port]``)."""
    candidate = raw.strip().rstrip("/")
    if not candidate or "*" in candidate:
        return None
    parsed = urlparse(candidate)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https") or not parsed.netloc:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    if parsed.path or parsed.params or parsed.query or parsed.fragment:
        return None
    return f"{scheme}://{parsed.netloc.lower()}"


def is_websocket_origin_allowed(
    origin: str | None,
    *,
    allowed_origins: Sequence[str],
    host: str | None = None,
) -> bool:
    """Validate a WebSocket handshake ``Origin`` header against configured CORS origins.

    Non-browser clients that omit the ``Origin`` header are allowed; browsers always
    send ``Origin`` per RFC 6455 and are enforced against the allowlist (or same-origin
    when the allowlist is empty).
    """
    if origin is None:
        return True
    if "*" in allowed_origins:
        return True

    normalized = normalize_origin(origin)
    if normalized is None:
        return False

    if allowed_origins:
        allowed_set = {
            canonical
            for entry in allowed_origins
            if (canonical := normalize_origin(entry)) is not None
        }
        return normalized in allowed_set

    if not host or not host.strip():
        return False
    return urlparse(normalized).netloc == host.strip().lower()
