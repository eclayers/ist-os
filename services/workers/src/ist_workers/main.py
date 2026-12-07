"""Temporal 1.37.0 Worker + Outbox Relay entrypoint for IST OS."""

from __future__ import annotations

import asyncio

from pydantic_settings import BaseSettings, SettingsConfigDict
from temporalio.client import Client
from temporalio.worker import Worker

from ist_workers.activities.ist_activities import ActivityEnvSettings, ISTWorkerActivities
from ist_workers.outbox_relay import OutboxRelayWorker
from ist_workers.workflows import (
    ApprovalDAGWorkflow,
    CertificateMintWorkflow,
    ForgeGitHubMirrorWorkflow,
    ForgeWebhookIngestWorkflow,
    TicketSLAWorkflow,
)


class WorkerSettings(BaseSettings):
    """Runtime settings for Temporal Python workers."""

    model_config = SettingsConfigDict(env_prefix="IST_WORKER_", extra="ignore")

    temporal_address: str = "localhost:7233"
    temporal_namespace: str = "default"
    task_queue: str = "ist-os-main"


def get_worker_settings() -> WorkerSettings:
    """Return validated worker settings."""
    return WorkerSettings()


async def run_worker_and_relay() -> None:
    """Run Temporal Worker and OutboxRelayWorker concurrently."""
    w_settings = get_worker_settings()
    env = ActivityEnvSettings()
    client = await Client.connect(
        w_settings.temporal_address,
        namespace=w_settings.temporal_namespace,
    )
    activities = ISTWorkerActivities(env)
    relay = OutboxRelayWorker(
        database_url=env.database_url,
        temporal_client=client,
        statement_timeout_ms=env.db_statement_timeout_ms,
    )
    stop_event = asyncio.Event()

    worker = Worker(
        client,
        task_queue=w_settings.task_queue,
        workflows=[
            ApprovalDAGWorkflow,
            TicketSLAWorkflow,
            CertificateMintWorkflow,
            ForgeWebhookIngestWorkflow,
            ForgeGitHubMirrorWorkflow,
        ],
        activities=[
            activities.notify_approver_node,
            activities.release_venue_booking_and_cancel_event,
            activities.finalize_event_approval_and_grant_jit,
            activities.escalate_ticket_80pct,
            activities.escalate_ticket_100pct,
            activities.mint_checked_in_certificates,
            activities.ingest_forge_webhook_activity,
            activities.mirror_repo_to_github_activity,
        ],
    )

    try:
        await asyncio.gather(
            worker.run(),
            relay.run_forever(stop_event),
        )
    finally:
        stop_event.set()
        await relay.close()
        await activities.close()


def main() -> None:
    """CLI entrypoint for `python -m ist_workers.main`."""
    asyncio.run(run_worker_and_relay())


if __name__ == "__main__":
    main()
