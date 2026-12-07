"""Pure ASGI middleware stack (zero BaseHTTPMiddleware) for IST OS Core API."""

from __future__ import annotations

import json
import logging
import re
import time
from contextvars import ContextVar
from typing import Any
from urllib.parse import unquote
from uuid import uuid4

from fastapi import FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

trace_id_var: ContextVar[str] = ContextVar("ist_trace_id", default="")

_ACCESS_LOGGER = logging.getLogger("ist_api.access")
_SAFE_TRACE_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_SENSITIVE_HEADERS = frozenset({b"authorization", b"cookie", b"set-cookie", b"x-api-key"})


def sanitize_raw_path(scope: Scope) -> str:
    """Sanitize raw ASGI path/raw_path against log injection while preserving percent-encoding."""
    raw_bytes = scope.get("raw_path")
    if isinstance(raw_bytes, bytes) and raw_bytes:
        text = raw_bytes.decode("latin-1", errors="replace")
    else:
        text = str(scope.get("path", "/"))
    # Strip control characters and CRLF even if percent-encoded
    decoded_preview = unquote(text)
    if "\r" in decoded_preview or "\n" in decoded_preview:
        return re.sub(r"[\r\n\x00-\x1f\x7f]", "_", decoded_preview)
    return re.sub(r"[\r\n\x00-\x1f\x7f]", "_", text)


def redact_pii_fields(payload: dict[str, Any]) -> dict[str, Any]:
    """Scrub sensitive tokens, emails, and medical OCR fields from structured logs."""
    redacted: dict[str, Any] = {}
    for key, value in payload.items():
        lowered = key.lower()
        if any(
            marker in lowered
            for marker in ("token", "jwt", "password", "secret", "cookie", "email", "ocr", "auth")
        ):
            redacted[key] = "[REDACTED]"
        elif isinstance(value, dict):
            redacted[key] = redact_pii_fields(value)
        else:
            redacted[key] = value
    return redacted


class TraceIDMiddleware:
    """Pure ASGI middleware propagating X-Trace-Id across ContextVar and HTTP responses."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return

        incoming_trace = ""
        for hdr_name, hdr_val in scope.get("headers", []):
            if hdr_name.lower() == b"x-trace-id":
                candidate = hdr_val.decode("ascii", errors="ignore").strip()
                if _SAFE_TRACE_RE.match(candidate):
                    incoming_trace = candidate
                break

        trace_id = incoming_trace or uuid4().hex
        token = trace_id_var.set(trace_id)

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"x-trace-id", trace_id.encode("ascii")))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper if scope["type"] == "http" else send)
        finally:
            trace_id_var.reset(token)


class SecurityHeadersMiddleware:
    """Pure ASGI middleware enforcing baseline HTTP security headers using raw scope['path']."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        raw_path = str(scope.get("path", "/"))
        is_auth_route = raw_path.startswith("/api/v1/identity/auth")

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.extend(
                    [
                        (b"x-content-type-options", b"nosniff"),
                        (b"x-frame-options", b"DENY"),
                        (b"referrer-policy", b"strict-origin-when-cross-origin"),
                    ]
                )
                if is_auth_route:
                    headers.append((b"cache-control", b"no-store"))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_wrapper)


class PIIRedactedLoggingMiddleware:
    """Pure ASGI access logger scrubbing PII and sanitizing Uvicorn 0.55 raw_path."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = time.perf_counter()
        status_code = 500
        sanitized_path = sanitize_raw_path(scope)
        method = str(scope.get("method", "GET"))

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", 500))
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
            has_sensitive = any(
                name.lower() in _SENSITIVE_HEADERS for name, _ in scope.get("headers", [])
            )
            log_record = {
                "event": "http_request",
                "trace_id": trace_id_var.get(""),
                "method": method,
                "path": sanitized_path,
                "status": status_code,
                "duration_ms": duration_ms,
                "auth_redacted": has_sensitive,
            }
            _ACCESS_LOGGER.info(json.dumps(log_record, separators=(",", ":")))


def register_pure_asgi_middlewares(app: FastAPI, *, allowed_hosts: list[str]) -> None:
    """Register TrustedHostMiddleware and Pure ASGI middlewares (never BaseHTTPMiddleware)."""
    app.add_middleware(PIIRedactedLoggingMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(TraceIDMiddleware)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts, www_redirect=False)
