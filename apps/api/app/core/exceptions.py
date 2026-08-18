"""Domain error hierarchy and the global exception handlers that render it.

Every error the API returns uses one consistent envelope::

    {"error": {"code": "not_found", "message": "...", "correlation_id": "..."}}

Domain code raises :class:`DomainError` subclasses and never deals with HTTP status
codes; the mapping lives here in one place.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import get_correlation_id

logger = logging.getLogger(__name__)

#: Spelled out rather than taken from `status`, whose name for this code changed between
#: Starlette releases (`..._UNPROCESSABLE_ENTITY` -> `..._UNPROCESSABLE_CONTENT`).
HTTP_422_UNPROCESSABLE_CONTENT = 422


# --------------------------------------------------------------------------- #
# Domain errors
# --------------------------------------------------------------------------- #


class DomainError(Exception):
    """Base class for all expected, domain-level failures.

    Subclasses declare their HTTP status and stable machine-readable ``code``.
    """

    status_code: int = status.HTTP_400_BAD_REQUEST
    code: str = "domain_error"
    default_message: str = "The request could not be completed."

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.message = message or self.default_message
        if code is not None:
            self.code = code
        self.details = details or {}
        super().__init__(self.message)


class NotFoundError(DomainError):
    """The resource does not exist, or does not belong to the caller.

    Deliberately also used for ownership mismatches: we never reveal that another
    user's ID exists.
    """

    status_code = status.HTTP_404_NOT_FOUND
    code = "not_found"
    default_message = "The requested resource was not found."


class ForbiddenError(DomainError):
    """The caller is authenticated but not permitted to perform this action.

    Not used for ownership-by-ID mismatches (those are :class:`NotFoundError`).
    """

    status_code = status.HTTP_403_FORBIDDEN
    code = "forbidden"
    default_message = "You are not allowed to perform this action."


class UnauthorizedError(DomainError):
    """Missing, malformed, or expired credentials."""

    status_code = status.HTTP_401_UNAUTHORIZED
    code = "unauthorized"
    default_message = "Authentication credentials were missing or invalid."


class ConflictError(DomainError):
    """The request conflicts with the current state of the resource."""

    status_code = status.HTTP_409_CONFLICT
    code = "conflict"
    default_message = "The request conflicts with the current state of the resource."


class ValidationError(DomainError):
    """Business-rule validation failed (as opposed to schema validation)."""

    status_code = HTTP_422_UNPROCESSABLE_CONTENT
    code = "validation_error"
    default_message = "The request was not valid."


class RateLimitError(DomainError):
    """Too many requests from this client."""

    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "rate_limited"
    default_message = "Too many requests. Please slow down."


class AIUnavailableError(DomainError):
    """The AI subsystem could not produce a safe, valid answer.

    Raised on provider failure, timeout, open circuit breaker, repeated
    structured-output validation failure, or a safety-check violation. Always
    fail-closed: we would rather return nothing than return something unsafe.
    """

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "ai_unavailable"
    default_message = (
        "The assistant is temporarily unavailable. Your data is unchanged; please try again."
    )


# --------------------------------------------------------------------------- #
# Envelope helpers
# --------------------------------------------------------------------------- #


def error_payload(code: str, message: str, **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "code": code,
        "message": message,
        "correlation_id": get_correlation_id(),
    }
    body.update(extra)
    return {"error": body}


def _json_error(
    status_code: int, code: str, message: str, headers: dict[str, str] | None = None, **extra: Any
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=error_payload(code, message, **extra),
        headers=headers,
    )


# --------------------------------------------------------------------------- #
# Handlers
# --------------------------------------------------------------------------- #


async def domain_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, DomainError)
    logger.info(
        "domain_error",
        extra={
            "error_code": exc.code,
            "status_code": exc.status_code,
            "path": request.url.path,
        },
    )
    headers = {"WWW-Authenticate": "Bearer"} if isinstance(exc, UnauthorizedError) else None
    extra = {"details": exc.details} if exc.details else {}
    return _json_error(exc.status_code, exc.code, exc.message, headers=headers, **extra)


async def http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    code = {
        status.HTTP_401_UNAUTHORIZED: "unauthorized",
        status.HTTP_403_FORBIDDEN: "forbidden",
        status.HTTP_404_NOT_FOUND: "not_found",
        status.HTTP_405_METHOD_NOT_ALLOWED: "method_not_allowed",
        status.HTTP_409_CONFLICT: "conflict",
        status.HTTP_429_TOO_MANY_REQUESTS: "rate_limited",
    }.get(exc.status_code, "http_error")
    detail = exc.detail if isinstance(exc.detail, str) else "Request failed."
    headers = dict(exc.headers) if exc.headers else None
    return _json_error(exc.status_code, code, detail, headers=headers)


async def request_validation_handler(request: Request, exc: Exception) -> JSONResponse:
    """Render FastAPI/Pydantic schema violations in our envelope."""
    assert isinstance(exc, RequestValidationError)
    fields = [
        {
            "field": ".".join(str(part) for part in err["loc"][1:]) or str(err["loc"][0]),
            "message": err["msg"],
            "type": err["type"],
        }
        for err in exc.errors()
    ]
    return _json_error(
        HTTP_422_UNPROCESSABLE_CONTENT,
        "validation_error",
        "One or more fields were invalid.",
        details={"fields": fields},
    )


async def integrity_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """A database constraint rejected the write.

    The constraint names themselves are not exposed to clients; they are logged.
    """
    assert isinstance(exc, IntegrityError)
    logger.warning("integrity_error", extra={"path": request.url.path}, exc_info=exc)
    return _json_error(
        status.HTTP_409_CONFLICT,
        "conflict",
        "The request conflicts with existing data.",
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Anything unexpected becomes an opaque 500 — never leak internals."""
    logger.exception("unhandled_exception", extra={"path": request.url.path})
    return _json_error(
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        "internal_error",
        "An unexpected error occurred.",
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Wire every handler above onto the application."""
    app.add_exception_handler(DomainError, domain_error_handler)
    app.add_exception_handler(RequestValidationError, request_validation_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(IntegrityError, integrity_error_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
