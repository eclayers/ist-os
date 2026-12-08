"""Transactional Outbox Relay Worker using FOR UPDATE SKIP LOCKED (batch LIMIT 20)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any
from uuid import UUID

from sqlalchemy import NullPool, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from temporalio.client import Client
from temporalio.exceptions import WorkflowAlreadyStartedError

from ist_workers.contracts import (
    ApprovalDAGInput,
    ApprovalNodeSpec,
    CertificateMintInput,
    ExemptionOcrInput,
    ForgeGitHubMirrorInput,
    ForgeWebhookIngestInput,
    TicketSLAInput,
)

_LOGGER = logging.getLogger("ist_workers.outbox")
_ANCHOR_CAMPUS_ID = UUID("00000000-0000-0000-0000-000000000001")
_BATCH_LIMIT = 20
_RPC_TIMEOUT_SEC = 1.0


class OutboxRelayWorker:
    """Polls ops_sla.temporal_outbox via FOR UPDATE SKIP LOCKED and starts Temporal workflows."""

    def __init__(
        self,
        *,
        database_url: str,
        temporal_client: Client,
        statement_timeout_ms: int = 3000,
    ) -> None:
        self.engine: AsyncEngine = create_async_engine(database_url, poolclass=NullPool)
        self.session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
            self.engine, expire_on_commit=False
        )
        self.temporal_client = temporal_client
        self.statement_timeout_ms = statement_timeout_ms

    async def close(self) -> None:
        await self.engine.dispose()

    def _build_workflow_call(
        self, workflow_type: str, payload: dict[str, Any]
    ) -> tuple[str, object]:
        if workflow_type == "ApprovalDAGWorkflow":
            nodes = [
                ApprovalNodeSpec(
                    node_id=str(n["node_id"]),
                    stage_name=str(n["stage_name"]),
                    approver_role=str(n["approver_role"]),
                    depends_on_node_ids=[str(d) for d in n.get("depends_on_node_ids", [])],
                    assigned_to=n.get("assigned_to"),
                )
                for n in payload.get("nodes", [])
            ]
            arg: object = ApprovalDAGInput(
                event_id=str(payload["event_id"]),
                campus_id=str(payload["campus_id"]),
                booking_id=str(payload["booking_id"]),
                organizer_id=str(payload["organizer_id"]),
                event_start_iso=str(payload["event_start_iso"]),
                event_end_iso=str(payload["event_end_iso"]),
                nodes=nodes,
            )
            return "ApprovalDAGWorkflow", arg
        if workflow_type == "TicketSLAWorkflow":
            arg = TicketSLAInput(
                ticket_id=str(payload["ticket_id"]),
                campus_id=str(payload["campus_id"]),
                severity=str(payload["severity"]),
                sla_hours=int(payload["sla_hours"]),
            )
            return "TicketSLAWorkflow", arg
        if workflow_type == "CertificateMintWorkflow":
            arg = CertificateMintInput(
                event_id=str(payload["event_id"]),
                campus_id=str(payload["campus_id"]),
                event_title=str(payload["event_title"]),
            )
            return "CertificateMintWorkflow", arg
        if workflow_type == "ForgeWebhookIngestWorkflow":
            arg = ForgeWebhookIngestInput(
                campus_id=str(payload["campus_id"]),
                repository_id=str(payload["repository_id"]),
                owner_user_id=payload.get("owner_user_id"),
                delivery_id=str(payload["delivery_id"]),
                event_type=str(payload["event_type"]),
                commit_sha=str(payload["commit_sha"]),
                commit_count=int(payload.get("commit_count", 1)),
                repo_full_name=str(payload.get("repo_full_name", "")),
            )
            return "ForgeWebhookIngestWorkflow", arg
        if workflow_type == "ForgeGitHubMirrorWorkflow":
            arg = ForgeGitHubMirrorInput(
                campus_id=str(payload["campus_id"]),
                repository_id=str(payload["repository_id"]),
                repo_full_name=str(payload["repo_full_name"]),
                github_mirror_url=str(payload["github_mirror_url"]),
            )
            return "ForgeGitHubMirrorWorkflow", arg
        if workflow_type == "ExemptionOcrWorkflow":
            arg = ExemptionOcrInput(
                exemption_id=str(payload["exemption_id"]),
                campus_id=str(payload["campus_id"]),
            )
            return "ExemptionOcrWorkflow", arg
        raise ValueError(f"Unsupported outbox workflow_type: {workflow_type}")

    async def _dispatch_single_row(self, row: dict[str, Any]) -> Exception | None:
        wf_name, arg = self._build_workflow_call(str(row["workflow_type"]), dict(row["payload"]))
        try:
            await asyncio.wait_for(
                self.temporal_client.start_workflow(
                    wf_name,
                    arg,
                    id=str(row["workflow_id"]),
                    task_queue=str(row["task_queue"]),
                ),
                timeout=_RPC_TIMEOUT_SEC,
            )
            return None
        except WorkflowAlreadyStartedError:
            return None
        except Exception as exc:  # noqa: BLE001
            return exc

    async def _discover_pending_campuses(self) -> list[UUID]:
        async with self.session_factory() as session, session.begin():
            await session.execute(
                text(
                    "SELECT set_config('app.campus_id', :cid, true), "
                    "       set_config('app.cross_campus', 'true', true), "
                    "       set_config('statement_timeout', :tms, true)"
                ),
                {"cid": str(_ANCHOR_CAMPUS_ID), "tms": str(self.statement_timeout_ms)},
            )
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT DISTINCT campus_id
                        FROM ops_sla.temporal_outbox
                        WHERE dispatched_at IS NULL
                        LIMIT 50
                        """
                    )
                )
            ).all()
            return [r[0] for r in rows]

    async def poll_once(self) -> int:
        """Relay up to 20 pending outbox rows per campus using FOR UPDATE SKIP LOCKED."""
        campuses = await self._discover_pending_campuses()
        dispatched_total = 0

        for campus_id in campuses:
            async with self.session_factory() as session, session.begin():
                await session.execute(
                    text(
                        "SELECT set_config('app.campus_id', :cid, true), "
                        "       set_config('app.cross_campus', 'false', true), "
                        "       set_config('statement_timeout', :tms, true)"
                    ),
                    {"cid": str(campus_id), "tms": str(self.statement_timeout_ms)},
                )
                rows = (
                    await session.execute(
                        text(
                            f"""
                            SELECT id, workflow_type, workflow_id, task_queue, payload
                            FROM ops_sla.temporal_outbox
                            WHERE dispatched_at IS NULL
                            ORDER BY created_at ASC
                            LIMIT {_BATCH_LIMIT}
                            FOR UPDATE SKIP LOCKED
                            """
                        )
                    )
                ).mappings().all()
                if not rows:
                    continue

                row_dicts = [dict(r) for r in rows]
                outcomes = await asyncio.gather(
                    *(self._dispatch_single_row(r) for r in row_dicts),
                    return_exceptions=False,
                )

                for row_data, err in zip(row_dicts, outcomes, strict=True):
                    if err is None:
                        await session.execute(
                            text(
                                """
                                UPDATE ops_sla.temporal_outbox
                                SET dispatched_at = now(),
                                    attempts = attempts + 1,
                                    last_error = NULL
                                WHERE id = :id
                                """
                            ),
                            {"id": row_data["id"]},
                        )
                        dispatched_total += 1
                    else:
                        err_text = f"{type(err).__name__}: {str(err)}"[:500]
                        _LOGGER.warning(
                            "Outbox dispatch retryable error id=%s wf=%s err=%s",
                            row_data["id"],
                            row_data["workflow_id"],
                            err_text,
                        )
                        await session.execute(
                            text(
                                """
                                UPDATE ops_sla.temporal_outbox
                                SET attempts = attempts + 1,
                                    last_error = :err
                                WHERE id = :id
                                """
                            ),
                            {"id": row_data["id"], "err": err_text},
                        )

        return dispatched_total

    async def run_forever(self, stop_event: asyncio.Event, poll_interval_sec: float = 0.5) -> None:
        """Run continuous outbox polling loop until stop_event is set."""
        while not stop_event.is_set():
            try:
                await self.poll_once()
            except Exception as exc:  # noqa: BLE001
                _LOGGER.exception("Outbox poll loop error: %s", type(exc).__name__)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop_event.wait(), timeout=poll_interval_sec)
