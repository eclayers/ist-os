"""Temporal 1.37.0 Worker + Outbox Relay entrypoint for IST OS."""

from __future__ import annotations

import asyncio
import contextlib
import logging

from pydantic_settings import BaseSettings, SettingsConfigDict
from temporalio.client import (
    Client,
    Schedule,
    ScheduleActionStartWorkflow,
    ScheduleAlreadyRunningError,
    ScheduleSpec,
)
from temporalio.worker import Worker

from ist_workers.activities.ist_activities import ActivityEnvSettings, ISTWorkerActivities
from ist_workers.contracts import PredictiveRadarInput
from ist_workers.outbox_relay import OutboxRelayWorker
from ist_workers.workflows import (
    ApprovalDAGWorkflow,
    CertificateMintWorkflow,
    ExemptionOcrWorkflow,
    ForgeGitHubMirrorWorkflow,
    ForgeWebhookIngestWorkflow,
    NightlyPredictiveRadarWorkflow,
    TicketSLAWorkflow,
)

_LOGGER = logging.getLogger("ist_workers.main")
_RADAR_SCHEDULE_ID = "ist-nightly-predictive-radar"


class WorkerSettings(BaseSettings):
    """Runtime settings for Temporal Python workers."""

    model_config = SettingsConfigDict(env_prefix="IST_WORKER_", extra="ignore")

    temporal_address: str = "localhost:7233"
    temporal_namespace: str = "default"
    task_queue: str = "ist-os-main"
    ai_task_queue: str = "ist-os-ai"


def get_worker_settings() -> WorkerSettings:
    """Return validated worker settings."""
    return WorkerSettings()


async def ensure_nightly_radar_schedule(client: Client, task_queue: str) -> None:
    """Idempotently register the 02:00 IST NightlyPredictiveRadarWorkflow schedule."""
    with contextlib.suppress(ScheduleAlreadyRunningError):
        await client.create_schedule(
            _RADAR_SCHEDULE_ID,
            Schedule(
                action=ScheduleActionStartWorkflow(
                    "NightlyPredictiveRadarWorkflow",
                    PredictiveRadarInput(),
                    id="nightly-predictive-radar",
                    task_queue=task_queue,
                ),
                spec=ScheduleSpec(
                    cron_expressions=["0 2 * * *"],
                    time_zone_name="Asia/Kolkata",
                ),
            ),
        )


async def run_worker_and_relay() -> None:
    """Run Temporal Worker and OutboxRelayWorker concurrently."""
    w_settings = get_worker_settings()
    env = ActivityEnvSettings()
    client = await Client.connect(
        w_settings.temporal_address,
        namespace=w_settings.temporal_namespace,
    )
    try:
        await ensure_nightly_radar_schedule(client, w_settings.ai_task_queue)
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning("Could not ensure nightly radar schedule: %s", type(exc).__name__)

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
    ai_worker = Worker(
        client,
        task_queue=w_settings.ai_task_queue,
        workflows=[
            ExemptionOcrWorkflow,
            NightlyPredictiveRadarWorkflow,
        ],
        activities=[
            activities.extract_exemption_ocr_activity,
            activities.discover_radar_campuses_activity,
            activities.generate_predictive_radar_brief_activity,
        ],
    )

    try:
        await asyncio.gather(
            worker.run(),
            ai_worker.run(),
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
