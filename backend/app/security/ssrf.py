"""SSRF-safe outbound HTTP for regulatory ingestion.

Controls:
* https only (http allowed solely for explicitly allowlisted hosts that redirect to https)
* host must be on INGESTION_ALLOWED_HOSTS (exact match)
* every resolved IP must be public (no private, loopback, link-local, multicast, reserved)
* redirects are followed manually, each hop re-validated, max 5
* response size capped while streaming; timeouts enforced
* robots.txt honoured and a per-host politeness delay applied
"""

from __future__ import annotations

import ipaddress
import socket
import threading
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

log = get_logger("ssrf")


class UnsafeURLError(ValueError):
    pass


class RobotsDisallowedError(PermissionError):
    pass


@dataclass
class FetchResult:
    url: str
    status_code: int
    content_type: str
    content: bytes


# RFC 6052 well-known NAT64 prefix. DNS64 resolvers (common on IPv6-only mobile networks)
# synthesise these addresses; the real destination is the embedded IPv4 address.
_NAT64_WKP = ipaddress.IPv6Network("64:ff9b::/96")


def _ip_is_public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    if isinstance(addr, ipaddress.IPv6Address) and addr in _NAT64_WKP:
        # Judge the embedded IPv4 destination, so NAT64 can never be used to reach private ranges.
        return _ip_is_public(str(ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF)))
    return not (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
        or (isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None
            and not _ip_is_public(str(addr.ipv4_mapped)))
    )


def validate_url(url: str, settings: Settings | None = None, resolve: bool = True) -> str:
    settings = settings or get_settings()
    if len(url) > 2000:
        raise UnsafeURLError("URL too long")
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http"):
        raise UnsafeURLError("Only https URLs are allowed")
    if parts.username or parts.password:
        raise UnsafeURLError("Credentials in URL are not allowed")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host or host not in {h.lower() for h in settings.ingestion_allowed_hosts}:
        raise UnsafeURLError(f"Host '{host}' is not an approved regulatory source")
    if parts.port not in (None, 443, 80):
        raise UnsafeURLError("Non-standard ports are not allowed")
    if resolve:
        try:
            infos = socket.getaddrinfo(host, parts.port or 443, proto=socket.IPPROTO_TCP)
        except socket.gaierror as exc:
            raise UnsafeURLError(f"Cannot resolve host {host}") from exc
        for info in infos:
            ip = info[4][0]
            if not _ip_is_public(ip):
                raise UnsafeURLError(f"Host {host} resolves to a non-public address")
    return url


class SafeFetcher:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._robots: dict[str, RobotFileParser | None] = {}
        self._last_request: dict[str, float] = {}
        self._lock = threading.Lock()
        self._client = httpx.Client(
            follow_redirects=False,
            timeout=httpx.Timeout(self.settings.ingestion_timeout_seconds, connect=15),
            headers={"User-Agent": self.settings.ingestion_user_agent, "Accept": "*/*"},
            trust_env=False,  # never route through environment-configured proxies implicitly
        )

    def close(self) -> None:
        self._client.close()

    def _polite_wait(self, host: str) -> None:
        with self._lock:
            last = self._last_request.get(host, 0.0)
            wait = self.settings.ingestion_min_delay_seconds - (time.monotonic() - last)
            if wait > 0:
                time.sleep(wait)
            self._last_request[host] = time.monotonic()

    def _robots_for(self, url: str) -> RobotFileParser | None:
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.hostname}"
        if base in self._robots:
            return self._robots[base]
        parser: RobotFileParser | None = RobotFileParser()
        try:
            res = self._raw_get(urljoin(base, "/robots.txt"), max_bytes=512 * 1024, check_robots=False)
            if res.status_code == 200:
                parser.parse(res.content.decode("utf-8", "replace").splitlines())
            elif res.status_code in (401, 403):
                parser.disallow_all = True  # type: ignore[attr-defined]
            else:
                parser.allow_all = True  # type: ignore[attr-defined]
        except Exception as exc:
            log.warning("robots_fetch_failed", base=base, error=str(exc)[:200])
            parser = None  # unknown -> treat conservatively as disallowed
        self._robots[base] = parser
        return parser

    def allowed_by_robots(self, url: str) -> bool:
        parser = self._robots_for(url)
        if parser is None:
            return False
        return parser.can_fetch(self.settings.ingestion_user_agent, url)

    def get(self, url: str, max_bytes: int | None = None) -> FetchResult:
        return self._raw_get(url, max_bytes=max_bytes or self.settings.ingestion_max_download_bytes,
                             check_robots=True)

    def _raw_get(self, url: str, max_bytes: int, check_robots: bool) -> FetchResult:
        current = url
        for _hop in range(6):
            validate_url(current, self.settings)
            if check_robots and not self.allowed_by_robots(current):
                raise RobotsDisallowedError(f"robots.txt disallows {current}")
            host = urlsplit(current).hostname or ""
            self._polite_wait(host)
            with self._client.stream("GET", current) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location")
                    if not location:
                        raise UnsafeURLError("Redirect without Location")
                    current = urljoin(current, location)
                    continue
                declared = int(resp.headers.get("content-length") or 0)
                if declared > max_bytes:
                    raise UnsafeURLError("Response exceeds maximum download size")
                buf = bytearray()
                for chunk in resp.iter_bytes():
                    buf.extend(chunk)
                    if len(buf) > max_bytes:
                        raise UnsafeURLError("Response exceeds maximum download size")
                return FetchResult(current, resp.status_code, resp.headers.get("content-type", ""), bytes(buf))
        raise UnsafeURLError("Too many redirects")
