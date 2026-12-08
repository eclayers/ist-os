"""Deterministic Temporal NightlyPredictiveRadarWorkflow (zero I/O imports)."""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from ist_workers.contracts import (
        CampusRadarBriefStats,
        PredictiveRadarInput,
        PredictiveRadarResult,
    )


@workflow.defn
class NightlyPredictiveRadarWorkflow:
    """Nightly 02:00 IST analytics & anonymous Pulse synthesis respecting DPDP Rule 10."""

    @workflow.run
    async def run(self, data: PredictiveRadarInput) -> PredictiveRadarResult:
        retry_opts = RetryPolicy(maximum_attempts=3)
        if data.campus_id:
            campus_ids = [data.campus_id]
        else:
            campus_ids = await workflow.execute_activity(
                "discover_radar_campuses_activity",
                start_to_close_timeout=timedelta(seconds=15),
                retry_policy=retry_opts,
            )

        total_minors = 0
        suppressed_count = 0
        for cid in campus_ids:
            out = await workflow.execute_activity(
                "generate_predictive_radar_brief_activity",
                PredictiveRadarInput(campus_id=cid, brief_date_iso=data.brief_date_iso),
                result_type=CampusRadarBriefStats,
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=retry_opts,
            )
            total_minors += out.minors_excluded
            if out.exam_focus_suppressed:
                suppressed_count += 1

        return PredictiveRadarResult(
            campuses_processed=len(campus_ids),
            total_minors_excluded=total_minors,
            exam_focus_suppressed_campuses=suppressed_count,
        )
