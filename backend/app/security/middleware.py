"""HTTP security middleware: headers, request size limits, CSRF, rate limiting, request ids."""

from __future__ import annotations

import time
import uuid

import structlog
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import Settings
from app.core.metrics import metrics
from app.security.ratelimit import limiter
from app.security.tokens import hash_token, verify_csrf

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CSRF_EXEMPT = {"/api/health", "/api/health/ready"}

log = structlog.get_logger("security")


def client_ip(request: Request) -> str:
    # Trust X-Forwarded-For only as set by our own reverse proxy (uvicorn --proxy-headers
    # with --forwarded-allow-ips restricts which peers may set it).
    return request.client.host if request.client else "unknown"


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        super().__init__(app)
        self.settings = settings

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        if len(request_id) > 64 or not request_id.replace("-", "").isalnum():
            request_id = uuid.uuid4().hex
        structlog.contextvars.bind_contextvars(request_id=request_id)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            elapsed = time.perf_counter() - start
            route = request.scope.get("route")
            metrics.observe_request(getattr(route, "path", "unmatched"), request.method, elapsed)
            structlog.contextvars.unbind_contextvars("request_id")
        h = response.headers
        h["X-Request-ID"] = request_id
        h["X-Content-Type-Options"] = "nosniff"
        h["X-Frame-Options"] = "DENY"
        h["Referrer-Policy"] = "strict-origin-when-cross-origin"
        h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
        h["Cross-Origin-Opener-Policy"] = "same-origin"
        h["Cross-Origin-Resource-Policy"] = "same-origin"
        # API responses are data only: lock CSP down completely.
        h.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        h.setdefault("Cache-Control", "no-store")
        if self.settings.is_production:
            h["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains; preload"
        return response


class BodySizeLimitMiddleware:
    """Rejects bodies above the limit, enforced on the stream (not just Content-Length)."""

    def __init__(self, app: ASGIApp, max_bytes: int, upload_max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes
        self.upload_max_bytes = upload_max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        ctype = headers.get(b"content-type", b"").decode("latin-1")
        limit = self.upload_max_bytes + 64 * 1024 if ctype.startswith("multipart/form-data") else self.max_bytes
        declared = headers.get(b"content-length")
        if declared is not None:
            try:
                if int(declared) > limit:
                    await _reject(send, 413, "Request body too large")
                    return
            except ValueError:
                await _reject(send, 400, "Invalid Content-Length")
                return
        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise _BodyTooLarge()
            return message

        try:
            await self.app(scope, limited_receive, send)
        except _BodyTooLarge:
            await _reject(send, 413, "Request body too large")


class _BodyTooLarge(Exception):
    pass


async def _reject(send: Send, status: int, detail: str) -> None:
    response = JSONResponse({"detail": detail}, status_code=status)
    await send({"type": "http.response.start", "status": status, "headers": response.raw_headers})
    await send({"type": "http.response.body", "body": response.body})


class CSRFMiddleware(BaseHTTPMiddleware):
    """Signed double-submit CSRF protection bound to the session.

    Unsafe requests must send header X-CSRF-Token equal to the csrf cookie, and the
    token's HMAC must bind to the current session token hash (or 'anon' when no session).
    The Origin header, when present, must be a trusted origin.
    """

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        super().__init__(app)
        self.settings = settings
        self.secret = settings.secret_key.get_secret_value()

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method in SAFE_METHODS or not request.url.path.startswith("/api") or request.url.path in CSRF_EXEMPT:
            return await call_next(request)
        origin = request.headers.get("origin")
        if origin and origin not in self.settings.cors_origins and origin != self.settings.public_base_url:
            log.warning("csrf_origin_rejected", origin=origin[:200], path=request.url.path, ip=client_ip(request))
            metrics.inc("security_events_total", {"type": "csrf_origin"})
            return JSONResponse({"detail": "Cross-origin request rejected"}, status_code=403)
        header = request.headers.get("x-csrf-token")
        cookie = request.cookies.get(self.settings.csrf_cookie_name)
        session_token = request.cookies.get(self.settings.session_cookie_name)
        binding = hash_token(session_token) if session_token else "anon"
        valid = bool(header and cookie and header == cookie and verify_csrf(self.secret, header, binding))
        if not valid and session_token:
            # A stale session cookie may exist while the user is (re)authenticating.
            valid = bool(header and cookie and header == cookie and verify_csrf(self.secret, header, "anon")
                         and request.url.path in {"/api/auth/login", "/api/auth/signup"})
        if not valid:
            log.warning("csrf_rejected", path=request.url.path, ip=client_ip(request))
            metrics.inc("security_events_total", {"type": "csrf"})
            return JSONResponse({"detail": "CSRF validation failed. Refresh the page and try again."},
                                status_code=403)
        return await call_next(request)


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        super().__init__(app)
        self.limit = settings.rate_limit_per_minute

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.url.path.startswith("/api/health"):
            return await call_next(request)
        ip = client_ip(request)
        allowed, retry = limiter.hit(f"global:{ip}", self.limit, 60)
        if not allowed:
            log.warning("rate_limited", scope="global", ip=ip, path=request.url.path)
            metrics.inc("rate_limit_violations_total", {"scope": "global"})
            return JSONResponse(
                {"detail": "Too many requests. Please slow down."},
                status_code=429,
                headers={"Retry-After": str(int(retry) + 1)},
            )
        return await call_next(request)
