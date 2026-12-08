"""Deterministic Temporal ExemptionOcrWorkflow (zero direct DB/S3/AI SDK imports)."""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from ist_workers.contracts import ExemptionOcrInput, ExemptionOcrResult


@workflow.defn
class ExemptionOcrWorkflow:
    """Runs Multimodal OCR & tamper scoring for uploaded medical/OD certificates."""

    @workflow.run
    async def run(self, data: ExemptionOcrInput) -> ExemptionOcrResult:
        res: ExemptionOcrResult = await workflow.execute_activity(
            "extract_exemption_ocr_activity",
            data,
            result_type=ExemptionOcrResult,
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(maximum_attempts=3),
        )
        return res
