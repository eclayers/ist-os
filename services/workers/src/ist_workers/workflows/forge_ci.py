"""Deterministic Temporal Forge CI & Mirror Workflows (zero direct I/O imports)."""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from ist_workers.contracts import ForgeGitHubMirrorInput, ForgeWebhookIngestInput


@workflow.defn
class ForgeWebhookIngestWorkflow:
    """Updates forge_pulse.repositories and records FORGE_COMMIT_BATCH into pow_artifacts."""

    @workflow.run
    async def run(self, data: ForgeWebhookIngestInput) -> str:
        result = await workflow.execute_activity(
            "ingest_forge_webhook_activity",
            data,
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(maximum_attempts=3),
        )
        return str(result)


@workflow.defn
class ForgeGitHubMirrorWorkflow:
    """Mirrors verified IST Forge repository state to a student's public GitHub repo."""

    @workflow.run
    async def run(self, data: ForgeGitHubMirrorInput) -> bool:
        ok = await workflow.execute_activity(
            "mirror_repo_to_github_activity",
            data,
            start_to_close_timeout=timedelta(seconds=60),
            retry_policy=RetryPolicy(maximum_attempts=3),
        )
        return bool(ok)
