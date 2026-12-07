"""FastAPI application-state dependency accessors."""

from __future__ import annotations

from fastapi import Request, WebSocket

from ist_api.core.storage import S3StorageClient
from ist_api.core.temporal import TemporalSignalClient
from ist_api.core.valkey import ValkeyClient


def get_valkey(request: Request) -> ValkeyClient:
    """Return shared async ValkeyClient from FastAPI lifespan state."""
    return request.app.state.valkey  # type: ignore[no-any-return]


def get_valkey_ws(websocket: WebSocket) -> ValkeyClient:
    """Return shared async ValkeyClient from WebSocket app state."""
    return websocket.app.state.valkey  # type: ignore[no-any-return]


def get_storage(request: Request) -> S3StorageClient:
    """Return shared aioboto3 S3StorageClient from FastAPI lifespan state."""
    return request.app.state.storage  # type: ignore[no-any-return]


def get_temporal_signals(request: Request) -> TemporalSignalClient:
    """Return lazy TemporalSignalClient from FastAPI lifespan state."""
    return request.app.state.temporal_signals  # type: ignore[no-any-return]
