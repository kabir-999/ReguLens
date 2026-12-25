"""ReguLens API application factory."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.routes import (
    alerts,
    assistant,
    auth,
    changes,
    documents,
    graph,
    impact,
    ingestion,
    reports,
    security,
    system,
    tasks,
    workspace,
)
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.rag.warmup import warm_models_in_background
from app.security.middleware import (
    BodySizeLimitMiddleware,
    CSRFMiddleware,
    RateLimitMiddleware,
    SecurityHeadersMiddleware,
)

log = get_logger("app")


def create_app() -> FastAPI:
    settings = get_settings()  # validates configuration; refuses to start if insecure in production
    configure_logging(settings.log_level, settings.log_json)

    app = FastAPI(
        title="ReguLens API",
        version="0.1.0",
        description="Regulatory intelligence and compliance monitoring API.",
        debug=False,
        docs_url=None if settings.is_production else "/api/docs",
        redoc_url=None,
        openapi_url=None if settings.is_production else "/api/openapi.json",
    )

    # Middleware executes outermost-last-added. Order (outer -> inner):
    # SecurityHeaders -> TrustedHost -> BodySize -> CORS -> RateLimit -> CSRF -> app
    app.add_middleware(CSRFMiddleware, settings=settings)
    app.add_middleware(RateLimitMiddleware, settings=settings)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-CSRF-Token", "X-Request-ID"],
        max_age=600,
    )
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_bytes,
                       upload_max_bytes=settings.max_upload_bytes)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.trusted_hosts)
    app.add_middleware(SecurityHeadersMiddleware, settings=settings)

    for r in (system, auth, alerts, documents, assistant, changes, impact, tasks, reports, graph, ingestion, workspace, security):
        app.include_router(r.router)

    @app.exception_handler(RequestValidationError)
    async def _validation(_req: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [{"field": ".".join(str(p) for p in e.get("loc", [])[1:]) or None, "message": e.get("msg", "Invalid")}
                  for e in exc.errors()][:20]
        return JSONResponse({"detail": "Validation failed", "errors": errors}, status_code=422)

    @app.exception_handler(HTTPException)
    async def _http(_req: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(Exception)
    async def _unhandled(req: Request, exc: Exception) -> JSONResponse:
        # Full details go to logs only; clients never see stack traces.
        log.exception("unhandled_error", path=req.url.path, method=req.method, error_type=type(exc).__name__)
        return JSONResponse({"detail": "An unexpected error occurred. The incident has been logged."}, status_code=500)

    @app.on_event("startup")
    async def _warm() -> None:
        warm_models_in_background(include_reranker=True)

    log.info("app_started", environment=settings.environment)
    return app


app = create_app()
