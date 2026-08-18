"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.exceptions import error_payload, register_exception_handlers
from app.core.logging import (
    CORRELATION_ID_HEADER,
    configure_logging,
    get_logger,
    set_correlation_id,
)
from app.core.ratelimit import limiter_for
from app.db.session import dispose_engine

logger = get_logger(__name__)

DESCRIPTION = """\
havBeat turns what you actually did into scored, versioned behavior metrics.

**Error format.** Every failure returns
`{"error": {"code", "message", "correlation_id"}}`. Quote the `correlation_id` when
reporting a problem.

**Ownership.** Requesting a resource that belongs to another account returns **404**, not
403 — the API never confirms that someone else's id exists.

**The assistant cannot change your data.** AI tools only record proposals; applying one
requires an explicit call to `POST /api/v1/ai/proposals/{id}/confirm`.
"""


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    logger.info(
        "application_startup",
        extra={
            "environment": settings.ENVIRONMENT,
            "ai_provider": settings.AI_PROVIDER.value,
        },
    )
    yield
    await dispose_engine()
    logger.info("application_shutdown")


def create_app() -> FastAPI:
    """Build the application. Used by uvicorn (`--factory`) and by the test suite."""
    configure_logging()

    app = FastAPI(
        title=settings.PROJECT_NAME,
        description=DESCRIPTION,
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    _register_middleware(app)
    register_exception_handlers(app)

    app.include_router(api_router, prefix=settings.API_V1_PREFIX)

    @app.get("/health", tags=["meta"], summary="Liveness probe")
    async def health() -> dict[str, str]:
        """Process liveness. Does not touch the database, so it stays fast and dependency-free."""
        return {"status": "ok", "environment": settings.ENVIRONMENT}

    return app


def _register_middleware(app: FastAPI) -> None:
    # CORS is added first so it is the outermost layer and can decorate error responses too.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", CORRELATION_ID_HEADER],
        expose_headers=[CORRELATION_ID_HEADER],
    )

    @app.middleware("http")
    async def correlation_id_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Bind a correlation id for the request and echo it back.

        An inbound `X-Request-ID` is honoured so a correlation id can span a whole
        client-side operation; otherwise one is generated.
        """
        correlation_id = set_correlation_id(request.headers.get(CORRELATION_ID_HEADER))
        response = await call_next(request)
        response.headers[CORRELATION_ID_HEADER] = correlation_id
        return response

    @app.middleware("http")
    async def rate_limit_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Apply the per-IP bucket for this path."""
        if not settings.RATE_LIMIT_ENABLED or request.method == "OPTIONS":
            return await call_next(request)

        path = request.url.path
        if path in {"/health", "/docs", "/redoc", "/openapi.json"}:
            return await call_next(request)

        client = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (
            request.client.host if request.client else "unknown"
        )
        limiter = limiter_for(path)
        allowed, remaining, retry_after = limiter.check(f"{client}:{limiter.limit}")

        if not allowed:
            logger.warning("rate_limited", extra={"path": path})
            return JSONResponse(
                status_code=429,
                content=error_payload("rate_limited", "Too many requests. Please slow down."),
                headers={"Retry-After": str(retry_after)},
            )

        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(limiter.limit)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        return response


#: Module-level app for `uvicorn app.main:app`. The factory form
#: (`uvicorn app.main:create_app --factory`) is preferred and is what the docs use.
app = create_app()
