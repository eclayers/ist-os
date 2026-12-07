"""Lazy Temporal 1.37.0 signal client for interactive workflow signals (starts via Outbox)."""

from __future__ import annotations

import asyncio
import logging

from temporalio.client import Client

from ist_api.core.config import settings

_LOGGER = logging.getLogger("ist_api.temporal")


class TemporalSignalClient:
    """Sends interactive Signals to already-running Temporal workflows."""

    def __init__(self) -> None:
        self._client: Client | None = None
        self._lock = asyncio.Lock()

    async def _get_client(self) -> Client:
        async with self._lock:
            if self._client is None:
                self._client = await asyncio.wait_for(
                    Client.connect(
                        settings.temporal_address,
                        namespace=settings.temporal_namespace,
                    ),
                    timeout=2.0,
                )
            return self._client

    async def signal_workflow(
        self,
        *,
        workflow_id: str,
        signal_name: str,
        arg: object,
    ) -> bool:
        """Send a Temporal signal with a 1s RPC timeout; returns False if unreachable/not found."""
        try:
            client = await self._get_client()
            handle = client.get_workflow_handle(workflow_id)
            await asyncio.wait_for(handle.signal(signal_name, arg), timeout=1.0)
            return True
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning(
                "Temporal signal failed workflow_id=%s signal=%s err=%s",
                workflow_id,
                signal_name,
                type(exc).__name__,
            )
            return False
