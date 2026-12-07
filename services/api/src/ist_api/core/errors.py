"""Deterministic RFC 9457 application/problem+json error envelope and SQLSTATE mapper."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError, ProgrammingError
from starlette.exceptions import HTTPException as StarletteHTTPException

from ist_api.core.middleware import trace_id_var

_LOGGER = logging.getLogger("ist_api.errors")


class ProblemDetail(BaseModel):
    """RFC 9457 Problem Details envelope emitted on all non-2xx API responses."""

    type: str
    title: str
    status: int
    detail: str
    code: str
    trace_id: str
    meta: dict[str, Any] | None = None


class AppProblemError(Exception):
    """Domain/security exception rendered deterministically as application/problem+json."""

    def __init__(
        self,
        *,
        status: int,
        code: str,
        title: str,
        detail: str,
        type_uri: str | None = None,
        meta: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code
        self.title = title
        self.detail = detail
        self.type_uri = type_uri or f"https://ist-os.edu.in/problems/{code.lower()}"
        self.meta = meta
        self.headers = headers


def _problem_response(
    *,
    status: int,
    code: str,
    title: str,
    detail: str,
    type_uri: str | None = None,
    meta: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = ProblemDetail(
        type=type_uri or f"https://ist-os.edu.in/problems/{code.lower()}",
        title=title,
        status=status,
        detail=detail,
        code=code,
        trace_id=trace_id_var.get(""),
        meta=meta,
    )
    resp_headers = dict(headers or {})
    resp_headers["Content-Type"] = "application/problem+json"
    return JSONResponse(
        status_code=status,
        content=body.model_dump(exclude_none=True),
        headers=resp_headers,
        media_type="application/problem+json",
    )


def _sqlstate(exc: BaseException) -> str | None:
    orig = getattr(exc, "orig", None)
    code = getattr(orig, "sqlstate", None)
    return str(code) if code is not None else None


def register_exception_handlers(app: FastAPI) -> None:
    """Attach deterministic RFC 9457 and SQLSTATE exception handlers to FastAPI."""

    @app.exception_handler(AppProblemError)
    async def handle_app_problem(_request: Request, exc: AppProblemError) -> JSONResponse:
        return _problem_response(
            status=exc.status,
            code=exc.code,
            title=exc.title,
            detail=exc.detail,
            type_uri=exc.type_uri,
            meta=exc.meta,
            headers=exc.headers,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exc(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = "HTTP_ERROR"
        if exc.status_code == 400:
            code = "BAD_REQUEST"
        elif exc.status_code == 401:
            code = "UNAUTHORIZED"
        elif exc.status_code == 403:
            code = "FORBIDDEN"
        elif exc.status_code == 404:
            code = "NOT_FOUND"
        elif exc.status_code == 409:
            code = "CONFLICT"
        elif exc.status_code == 429:
            code = "RATE_LIMITED"
        return _problem_response(
            status=exc.status_code,
            code=code,
            title=code.replace("_", " ").title(),
            detail=str(exc.detail),
            headers=dict(exc.headers) if exc.headers else None,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        sanitized_errors = [
            {
                "loc": list(err.get("loc", ())),
                "msg": str(err.get("msg", "Invalid input")),
                "type": str(err.get("type", "value_error")),
            }
            for err in exc.errors()
        ]
        return _problem_response(
            status=422,
            code="VALIDATION_ERROR",
            title="Request Validation Failed",
            detail="One or more request parameters failed schema validation.",
            meta={"errors": sanitized_errors},
        )

    @app.exception_handler(IntegrityError)
    async def handle_integrity_error(_request: Request, exc: IntegrityError) -> JSONResponse:
        state = _sqlstate(exc)
        if state == "23P01":
            return _problem_response(
                status=409,
                code="VENUE_SLOT_CONFLICT",
                title="Venue Slot Conflict",
                detail="Requested venue time window overlaps an existing active booking.",
            )
        if state == "23505":
            return _problem_response(
                status=409,
                code="RESOURCE_CONFLICT",
                title="Resource Conflict",
                detail="A resource with the same unique identifier already exists.",
            )
        if state == "23514":
            return _problem_response(
                status=400,
                code="CONSTRAINT_VIOLATION",
                title="Constraint Violation",
                detail="Request violates an institutional data integrity constraint.",
            )
        return _problem_response(
            status=409,
            code="INTEGRITY_ERROR",
            title="Data Integrity Conflict",
            detail="Operation conflicted with database integrity rules.",
        )

    @app.exception_handler(ProgrammingError)
    async def handle_programming_error(_request: Request, exc: ProgrammingError) -> JSONResponse:
        state = _sqlstate(exc)
        if state == "42501":
            return _problem_response(
                status=403,
                code="FORBIDDEN",
                title="Access Denied",
                detail="Insufficient permissions for the requested campus resource.",
            )
        _LOGGER.error(
            "Database programming error sqlstate=%s trace_id=%s",
            state,
            trace_id_var.get(""),
        )
        return _problem_response(
            status=500,
            code="INTERNAL_ERROR",
            title="Internal Server Error",
            detail="An internal error occurred while processing the request.",
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        _LOGGER.exception(
            "Unhandled server exception type=%s trace_id=%s",
            type(exc).__name__,
            trace_id_var.get(""),
        )
        return _problem_response(
            status=500,
            code="INTERNAL_ERROR",
            title="Internal Server Error",
            detail="An unexpected error occurred.",
        )
