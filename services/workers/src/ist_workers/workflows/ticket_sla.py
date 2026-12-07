"""Deterministic Temporal TicketSLAWorkflow (zero direct DB/Valkey/HTTP imports)."""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from ist_workers.contracts import TicketEscalationInput, TicketSLAInput


@workflow.defn
class TicketSLAWorkflow:
    """Durable 80% Ops warning and 100% Dean auto-escalation timer workflow."""

    def __init__(self) -> None:
        self.resolved: bool = False
        self.resolved_by: str | None = None

    @workflow.signal
    def ticket_resolved(self, resolved_by: str) -> None:
        self.resolved = True
        self.resolved_by = resolved_by

    @workflow.run
    async def run(self, data: TicketSLAInput) -> str:
        total_seconds = float(data.sla_hours) * 3600.0
        t_80 = timedelta(seconds=total_seconds * 0.8)
        t_remaining = timedelta(seconds=total_seconds * 0.2)
        retry_opts = RetryPolicy(maximum_attempts=3)

        try:
            await workflow.wait_condition(lambda: self.resolved, timeout=t_80)
            return "RESOLVED_ON_TIME"
        except TimeoutError:
            await workflow.execute_activity(
                "escalate_ticket_80pct",
                TicketEscalationInput(
                    ticket_id=data.ticket_id,
                    campus_id=data.campus_id,
                    severity=data.severity,
                ),
                start_to_close_timeout=timedelta(seconds=15),
                retry_policy=retry_opts,
            )

        try:
            await workflow.wait_condition(lambda: self.resolved, timeout=t_remaining)
            return "RESOLVED_AFTER_WARNING"
        except TimeoutError:
            await workflow.execute_activity(
                "escalate_ticket_100pct",
                TicketEscalationInput(
                    ticket_id=data.ticket_id,
                    campus_id=data.campus_id,
                    severity=data.severity,
                ),
                start_to_close_timeout=timedelta(seconds=15),
                retry_policy=retry_opts,
            )
            return "BREACHED_ESCALATED_TO_DEAN"
