"""Deterministic Temporal CertificateMintWorkflow (zero direct DB/Valkey/S3 imports)."""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from ist_workers.contracts import CertificateMintInput


@workflow.defn
class CertificateMintWorkflow:
    """Mints verifiable PDF certificates for checked-in attendees and writes pow_artifacts."""

    @workflow.run
    async def run(self, data: CertificateMintInput) -> int:
        minted = await workflow.execute_activity(
            "mint_checked_in_certificates",
            data,
            start_to_close_timeout=timedelta(seconds=60),
            retry_policy=RetryPolicy(maximum_attempts=3),
        )
        return int(minted)
