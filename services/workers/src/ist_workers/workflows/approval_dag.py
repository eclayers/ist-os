"""Deterministic Temporal ApprovalDAGWorkflow (zero direct DB/Valkey/HTTP imports)."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from ist_workers.contracts import (
        ApprovalDAGInput,
        FinalizeApprovalInput,
        NotifyApproverInput,
        RejectApprovalInput,
    )


@workflow.defn
class ApprovalDAGWorkflow:
    """Evaluates parallel approval DAGs, compensates on reject, grants 48h JIT role on approve."""

    def __init__(self) -> None:
        self._decisions: dict[str, str] = {}
        self._notified: set[str] = set()
        self._dirty: bool = False
        self._reject_reason: str = "Rejected by approver"

    @workflow.signal
    def node_decided(self, payload: dict[str, Any]) -> None:
        node_id = str(payload.get("node_id", ""))
        decision = str(payload.get("decision", ""))
        if node_id and decision:
            self._decisions[node_id] = decision
            if payload.get("comment"):
                self._reject_reason = str(payload["comment"])
            self._dirty = True

    @workflow.run
    async def run(self, data: ApprovalDAGInput) -> str:
        for node in data.nodes:
            self._decisions.setdefault(node.node_id, "PENDING")

        retry_opts = RetryPolicy(maximum_attempts=3)
        while True:
            self._dirty = False

            if any(v == "REJECTED" for v in self._decisions.values()):
                await workflow.execute_activity(
                    "release_venue_booking_and_cancel_event",
                    RejectApprovalInput(
                        campus_id=data.campus_id,
                        event_id=data.event_id,
                        booking_id=data.booking_id,
                        reason=self._reject_reason,
                    ),
                    start_to_close_timeout=timedelta(seconds=15),
                    retry_policy=retry_opts,
                )
                return "REJECTED"

            if all(v in ("APPROVED", "SKIPPED") for v in self._decisions.values()):
                await workflow.execute_activity(
                    "finalize_event_approval_and_grant_jit",
                    FinalizeApprovalInput(
                        campus_id=data.campus_id,
                        event_id=data.event_id,
                        booking_id=data.booking_id,
                        organizer_id=data.organizer_id,
                        event_start_iso=data.event_start_iso,
                        event_end_iso=data.event_end_iso,
                    ),
                    start_to_close_timeout=timedelta(seconds=20),
                    retry_policy=retry_opts,
                )
                return "APPROVED"

            ready = [
                n
                for n in data.nodes
                if self._decisions.get(n.node_id) == "PENDING"
                and n.node_id not in self._notified
                and all(
                    self._decisions.get(dep) in ("APPROVED", "SKIPPED")
                    for dep in n.depends_on_node_ids
                )
            ]
            if ready:
                for n in ready:
                    self._notified.add(n.node_id)
                await asyncio.gather(
                    *(
                        workflow.execute_activity(
                            "notify_approver_node",
                            NotifyApproverInput(
                                campus_id=data.campus_id,
                                event_id=data.event_id,
                                node_id=n.node_id,
                                stage_name=n.stage_name,
                                approver_role=n.approver_role,
                                assigned_to=n.assigned_to,
                            ),
                            start_to_close_timeout=timedelta(seconds=10),
                            retry_policy=retry_opts,
                        )
                        for n in ready
                    )
                )

            await workflow.wait_condition(lambda: self._dirty)
