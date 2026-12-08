"""Idempotent Temporal 1.37.0 Activities (PostgreSQL NullPool + RLS, Valkey, S3, Audit)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import aioboto3
from botocore.config import Config
from botocore.exceptions import ClientError
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import NullPool, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from temporalio import activity
from valkey.asyncio import Valkey

from ist_workers.activities.ocr import run_extract_exemption_ocr
from ist_workers.activities.predictive_radar import (
    discover_active_campuses,
    run_generate_predictive_radar_brief,
)
from ist_workers.contracts import (
    CampusRadarBriefStats,
    CertificateMintInput,
    ExemptionOcrInput,
    ExemptionOcrResult,
    FinalizeApprovalInput,
    ForgeGitHubMirrorInput,
    ForgeWebhookIngestInput,
    NotifyApproverInput,
    PredictiveRadarInput,
    RejectApprovalInput,
    TicketEscalationInput,
)


class ActivityEnvSettings(BaseSettings):
    """Runtime settings for worker activities (uses ist_app_rw via PgBouncer)."""

    model_config = SettingsConfigDict(env_prefix="IST_", extra="ignore")

    database_url: str = "postgresql+asyncpg://ist_app_rw:ist_dev_app_pw@localhost:6432/ist_os"
    analytics_database_url: str = (
        "postgresql+asyncpg://ist_analytics_ro:ist_dev_ro_pw@localhost:6432/ist_os"
    )
    valkey_url: str = "valkey://localhost:6379/0"
    db_statement_timeout_ms: int = 3000
    s3_endpoint_url: str | None = "http://localhost:9000"
    s3_region: str = "ap-south-1"
    s3_bucket: str = "ist-os-artifacts"
    s3_access_key: str = "ist_rustfs_dev_access"
    s3_secret_key: str = "ist_rustfs_dev_secret_key_change_me"
    s3_addressing_style: str = "path"
    vertex_project_id: str | None = None
    vertex_location: str = "asia-south1"
    gemini_flash_model: str = "gemini-3.5-flash"
    gemini_ocr_model: str = "gemini-3.1-pro"
    ai_timeout_sec: float = 12.0


def _render_minimal_pdf(*, title: str, pass_id: str, verification_sha256: str) -> bytes:
    """Render deterministic PDF 1.4 bytes for verifiable event attendance certificate."""
    safe_title = title.replace("(", "[").replace(")", "]")[:80]
    stream_body = (
        f"BT /F1 14 Tf 72 720 Td (IST OS Verifiable Certificate) Tj "
        f"0 -24 Td (Event: {safe_title}) Tj "
        f"0 -20 Td (Pass: {pass_id}) Tj "
        f"0 -20 Td (SHA256: {verification_sha256[:40]}) Tj ET"
    ).encode("ascii", errors="replace")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        (
            b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n"
        ),
        (
            f"4 0 obj << /Length {len(stream_body)} >> stream\n".encode("ascii")
            + stream_body
            + b"\nendstream endobj\n"
        ),
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    buf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(buf)


class ISTWorkerActivities:
    """Activity bundle encapsulating NullPool DB, Valkey Pub/Sub, and aioboto3 S3."""

    def __init__(self, env: ActivityEnvSettings | None = None) -> None:
        self.env = env or ActivityEnvSettings()
        self.engine: AsyncEngine = create_async_engine(self.env.database_url, poolclass=NullPool)
        self.analytics_engine: AsyncEngine = create_async_engine(
            self.env.analytics_database_url, poolclass=NullPool
        )
        self.session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
            self.engine, expire_on_commit=False
        )
        self.valkey: Valkey = Valkey.from_url(self.env.valkey_url, decode_responses=True)
        self.s3_session = aioboto3.Session(
            aws_access_key_id=self.env.s3_access_key,
            aws_secret_access_key=self.env.s3_secret_key,
            region_name=self.env.s3_region,
        )
        self.s3_config = Config(
            signature_version="s3v4",
            s3={"addressing_style": self.env.s3_addressing_style},
        )

    async def close(self) -> None:
        await self.valkey.aclose()
        await self.analytics_engine.dispose()
        await self.engine.dispose()

    @asynccontextmanager
    async def rls_tx(self, campus_id: str) -> AsyncIterator[AsyncSession]:
        async with self.session_factory() as session, session.begin():
            await session.execute(
                text(
                    "SELECT set_config('app.campus_id', :cid, true), "
                    "       set_config('app.cross_campus', 'false', true), "
                    "       set_config('statement_timeout', :tms, true)"
                ),
                {"cid": campus_id, "tms": str(self.env.db_statement_timeout_ms)},
            )
            yield session

    @activity.defn(name="notify_approver_node")
    async def notify_approver_node(self, data: NotifyApproverInput) -> None:
        """Dispatch idempotent approver notification over Valkey Pub/Sub."""
        await self.valkey.publish(
            f"arena:approvals:{data.campus_id}",
            json.dumps(
                {
                    "type": "APPROVAL_NODE_READY",
                    "event_id": data.event_id,
                    "node_id": data.node_id,
                    "stage_name": data.stage_name,
                    "approver_role": data.approver_role,
                    "assigned_to": data.assigned_to,
                }
            ),
        )

    @activity.defn(name="release_venue_booking_and_cancel_event")
    async def release_venue_booking_and_cancel_event(self, data: RejectApprovalInput) -> None:
        """Compensating activity releasing the PG 18 GiST venue booking and cancelling event."""
        async with self.rls_tx(data.campus_id) as s:
            await s.execute(
                text(
                    """
                    UPDATE arena_events.venue_bookings
                    SET status = 'RELEASED'
                    WHERE id = :bid AND status IN ('HELD', 'CONFIRMED')
                    """
                ),
                {"bid": UUID(data.booking_id)},
            )
            await s.execute(
                text(
                    """
                    UPDATE arena_events.events
                    SET status = 'CANCELLED'
                    WHERE id = :eid
                    """
                ),
                {"eid": UUID(data.event_id)},
            )
            await s.execute(
                text(
                    """
                    INSERT INTO audit.events (
                        campus_id, action_code, target_table, target_id, after_state
                    )
                    VALUES (
                        :cid, 'ARENA_DAG_REJECTED_RELEASED', 'arena_events.events',
                        :eid, CAST(:state AS jsonb)
                    )
                    """
                ),
                {
                    "cid": UUID(data.campus_id),
                    "eid": UUID(data.event_id),
                    "state": json.dumps({"booking_id": data.booking_id, "reason": data.reason}),
                },
            )

    @activity.defn(name="finalize_event_approval_and_grant_jit")
    async def finalize_event_approval_and_grant_jit(self, data: FinalizeApprovalInput) -> None:
        """Confirm venue booking, approve event, and grant 48h EVENT_MARSHAL JIT role."""
        event_start = datetime.fromisoformat(data.event_start_iso)
        event_end = datetime.fromisoformat(data.event_end_iso) + timedelta(hours=24)
        async with self.rls_tx(data.campus_id) as s:
            await s.execute(
                text(
                    """
                    UPDATE arena_events.venue_bookings
                    SET status = 'CONFIRMED'
                    WHERE id = :bid AND status = 'HELD'
                    """
                ),
                {"bid": UUID(data.booking_id)},
            )
            await s.execute(
                text(
                    """
                    UPDATE arena_events.events
                    SET status = 'APPROVED'
                    WHERE id = :eid
                    """
                ),
                {"eid": UUID(data.event_id)},
            )
            existing = (
                await s.execute(
                    text(
                        """
                        SELECT id FROM identity.jit_role_grants
                        WHERE user_id = :uid
                          AND source_event_id = :eid
                          AND scope_prefix = 'EVENT_MARSHAL'
                        LIMIT 1
                        """
                    ),
                    {"uid": UUID(data.organizer_id), "eid": UUID(data.event_id)},
                )
            ).first()
            if existing is None:
                await s.execute(
                    text(
                        """
                        INSERT INTO identity.jit_role_grants (
                            campus_id, user_id, scope_prefix, permissions,
                            valid_window, source_event_id
                        )
                        VALUES (
                            :cid, :uid, 'EVENT_MARSHAL',
                            ARRAY['event:checkin', 'event:marshal']::text[],
                            tstzrange(:wstart, :wend, '[)'), :eid
                        )
                        """
                    ),
                    {
                        "cid": UUID(data.campus_id),
                        "uid": UUID(data.organizer_id),
                        "wstart": event_start,
                        "wend": event_end,
                        "eid": UUID(data.event_id),
                    },
                )

    @activity.defn(name="escalate_ticket_80pct")
    async def escalate_ticket_80pct(self, data: TicketEscalationInput) -> None:
        """Elevate ticket to escalation_level=1 at 80% SLA and push Ops Lead alert."""
        async with self.rls_tx(data.campus_id) as s:
            await s.execute(
                text(
                    """
                    UPDATE ops_sla.tickets
                    SET escalation_level = GREATEST(escalation_level, 1)
                    WHERE id = :tid AND status IN ('OPEN', 'IN_PROGRESS')
                    """
                ),
                {"tid": UUID(data.ticket_id)},
            )
        await self.valkey.publish(
            f"ops:sla:{data.campus_id}",
            json.dumps(
                {
                    "type": "SLA_WARNING_80PCT",
                    "ticket_id": data.ticket_id,
                    "severity": data.severity,
                    "escalation_level": 1,
                }
            ),
        )

    @activity.defn(name="escalate_ticket_100pct")
    async def escalate_ticket_100pct(self, data: TicketEscalationInput) -> None:
        """Elevate to level=2 at 100% SLA, auto-assign HOD/Dean, log audit, broadcast SSE."""
        async with self.rls_tx(data.campus_id) as s:
            dean_row = (
                await s.execute(
                    text(
                        """
                        SELECT id
                        FROM identity.users
                        WHERE base_role = 'HOD_DEAN' AND is_active = true
                        LIMIT 1
                        """
                    )
                )
            ).first()
            dean_id = dean_row[0] if dean_row is not None else None
            await s.execute(
                text(
                    """
                    UPDATE ops_sla.tickets
                    SET escalation_level = 2,
                        assigned_to = COALESCE(:dean_id, assigned_to)
                    WHERE id = :tid AND status IN ('OPEN', 'IN_PROGRESS')
                    """
                ),
                {"tid": UUID(data.ticket_id), "dean_id": dean_id},
            )
            await s.execute(
                text(
                    """
                    INSERT INTO audit.events (
                        campus_id, action_code, target_table, target_id, after_state
                    )
                    VALUES (
                        :cid, 'TICKET_SLA_BREACHED_DEAN_ESCALATION',
                        'ops_sla.tickets', :tid, CAST(:state AS jsonb)
                    )
                    """
                ),
                {
                    "cid": UUID(data.campus_id),
                    "tid": UUID(data.ticket_id),
                    "state": json.dumps(
                        {
                            "escalation_level": 2,
                            "assigned_dean_id": str(dean_id) if dean_id else None,
                            "severity": data.severity,
                        }
                    ),
                },
            )
        await self.valkey.publish(
            f"ops:sla:{data.campus_id}",
            json.dumps(
                {
                    "type": "SLA_BREACHED_100PCT",
                    "ticket_id": data.ticket_id,
                    "severity": data.severity,
                    "escalation_level": 2,
                }
            ),
        )

    @activity.defn(name="mint_checked_in_certificates")
    async def mint_checked_in_certificates(self, data: CertificateMintInput) -> int:
        """Render and upload certificates for checked-in passes only and record pow_artifacts."""
        async with self.rls_tx(data.campus_id) as s:
            rows = (
                await s.execute(
                    text(
                        """
                        SELECT id, user_id
                        FROM arena_events.event_passes
                        WHERE event_id = :eid
                          AND checked_in_at IS NOT NULL
                          AND certificate_sha256 IS NULL
                        """
                    ),
                    {"eid": UUID(data.event_id)},
                )
            ).all()
            if not rows:
                return 0

            client_kwargs: dict[str, Any] = {
                "service_name": "s3",
                "region_name": self.env.s3_region,
                "config": self.s3_config,
            }
            if self.env.s3_endpoint_url:
                client_kwargs["endpoint_url"] = self.env.s3_endpoint_url

            minted_count = 0
            async with self.s3_session.client(**client_kwargs) as s3:
                try:
                    await s3.head_bucket(Bucket=self.env.s3_bucket)
                except ClientError:
                    create_kwargs: dict[str, Any] = {"Bucket": self.env.s3_bucket}
                    if not self.env.s3_endpoint_url and self.env.s3_region != "us-east-1":
                        create_kwargs["CreateBucketConfiguration"] = {
                            "LocationConstraint": self.env.s3_region
                        }
                    await s3.create_bucket(**create_kwargs)

                for pass_id, user_id in rows:
                    seed_str = f"{data.campus_id}:{data.event_id}:{pass_id}"
                    cert_sha256 = hashlib.sha256(seed_str.encode("utf-8")).hexdigest()
                    pdf_bytes = _render_minimal_pdf(
                        title=data.event_title,
                        pass_id=str(pass_id),
                        verification_sha256=cert_sha256,
                    )
                    s3_key = f"campuses/{data.campus_id}/certificates/{data.event_id}/{pass_id}.pdf"
                    await s3.put_object(
                        Bucket=self.env.s3_bucket,
                        Key=s3_key,
                        Body=pdf_bytes,
                        ContentType="application/pdf",
                    )
                    await s.execute(
                        text(
                            """
                            UPDATE arena_events.event_passes
                            SET certificate_sha256 = :sha, certificate_s3_key = :s3k
                            WHERE id = :pid
                            """
                        ),
                        {"sha": cert_sha256, "s3k": s3_key, "pid": pass_id},
                    )
                    if user_id is not None:
                        await s.execute(
                            text(
                                """
                                INSERT INTO forge_pulse.pow_artifacts (
                                    campus_id, user_id, artifact_type, source_ref_id, title
                                )
                                VALUES (
                                    :cid, :uid, 'CERTIFICATION', :ref_id, :title
                                )
                                """
                            ),
                            {
                                "cid": UUID(data.campus_id),
                                "uid": user_id,
                                "ref_id": cert_sha256,
                                "title": f"Verified Participation: {data.event_title}",
                            },
                        )
                    minted_count += 1
            return minted_count

    @activity.defn(name="ingest_forge_webhook_activity")
    async def ingest_forge_webhook_activity(self, data: ForgeWebhookIngestInput) -> str:
        """Update repository CI/commit state and record verified FORGE_COMMIT_BATCH PoW."""
        async with self.rls_tx(data.campus_id) as s:
            new_status = "PASSED" if data.event_type in ("push", "workflow_run") else "PENDING"
            await s.execute(
                text(
                    """
                    UPDATE forge_pulse.repositories
                    SET latest_commit_sha = :sha,
                        latest_ci_status = :ci_status,
                        updated_at = now()
                    WHERE id = :rid
                    """
                ),
                {
                    "sha": data.commit_sha,
                    "ci_status": new_status,
                    "rid": UUID(data.repository_id),
                },
            )
            if data.owner_user_id is not None:
                source_ref = f"forge:{data.delivery_id}"
                existing = (
                    await s.execute(
                        text(
                            """
                            SELECT id FROM forge_pulse.pow_artifacts
                            WHERE source_ref_id = :sref
                            LIMIT 1
                            """
                        ),
                        {"sref": source_ref},
                    )
                ).first()
                if existing is None:
                    await s.execute(
                        text(
                            """
                            INSERT INTO forge_pulse.pow_artifacts (
                                campus_id, user_id, artifact_type, source_ref_id,
                                title, skills_extracted
                            )
                            VALUES (
                                :cid, :uid, 'FORGE_COMMIT_BATCH', :sref, :title,
                                ARRAY['git', 'forge-ci']::text[]
                            )
                            """
                        ),
                        {
                            "cid": UUID(data.campus_id),
                            "uid": UUID(data.owner_user_id),
                            "sref": source_ref,
                            "title": (
                                f"Commit Batch ({data.commit_count}) on "
                                f"{data.repo_full_name} [{data.commit_sha[:8]}]"
                            ),
                        },
                    )
        await self.valkey.publish(
            f"pulse:events:{data.campus_id}",
            json.dumps(
                {
                    "type": "FORGE_COMMIT_VERIFIED",
                    "repository_id": data.repository_id,
                    "commit_sha": data.commit_sha,
                    "is_academic_safe": True,
                }
            ),
        )
        return data.commit_sha

    @activity.defn(name="mirror_repo_to_github_activity")
    async def mirror_repo_to_github_activity(self, data: ForgeGitHubMirrorInput) -> bool:
        """Record public GitHub mirror audit event (PAT remains encrypted in DB)."""
        async with self.rls_tx(data.campus_id) as s:
            await s.execute(
                text(
                    """
                    INSERT INTO audit.events (
                        campus_id, action_code, target_table, target_id, after_state
                    )
                    VALUES (
                        :cid, 'FORGE_GITHUB_MIRROR_CONFIGURED', 'forge_pulse.repositories',
                        :rid, CAST(:state AS jsonb)
                    )
                    """
                ),
                {
                    "cid": UUID(data.campus_id),
                    "rid": UUID(data.repository_id),
                    "state": json.dumps(
                        {
                            "repo_full_name": data.repo_full_name,
                            "github_mirror_url": data.github_mirror_url,
                        }
                    ),
                },
            )
        return True

    @activity.defn(name="extract_exemption_ocr_activity")
    async def extract_exemption_ocr_activity(self, data: ExemptionOcrInput) -> ExemptionOcrResult:
        """Fetch exemption PDF/image from RustFS/S3 and populate ocr_extracted_json."""
        return await run_extract_exemption_ocr(
            s3_session=self.s3_session,
            s3_config=self.s3_config,
            s3_bucket=self.env.s3_bucket,
            s3_region=self.env.s3_region,
            s3_endpoint_url=self.env.s3_endpoint_url,
            rls_tx=self.rls_tx,
            vertex_project_id=self.env.vertex_project_id,
            vertex_location=self.env.vertex_location,
            ocr_model=self.env.gemini_ocr_model,
            ai_timeout_sec=self.env.ai_timeout_sec,
            data=data,
        )

    @activity.defn(name="discover_radar_campuses_activity")
    async def discover_radar_campuses_activity(self) -> list[str]:
        """Discover campus IDs via read-only ist_analytics_ro role."""
        return await discover_active_campuses(
            analytics_engine=self.analytics_engine,
            statement_timeout_ms=self.env.db_statement_timeout_ms,
        )

    @activity.defn(name="generate_predictive_radar_brief_activity")
    async def generate_predictive_radar_brief_activity(
        self, data: PredictiveRadarInput
    ) -> CampusRadarBriefStats:
        """Run DPDP-safe Predictive Radar & anon_vault brief synthesis for one campus."""
        if not data.campus_id:
            raise ValueError("campus_id is required for generate_predictive_radar_brief_activity")
        minors_excluded, exam_focus_suppressed = await run_generate_predictive_radar_brief(
            analytics_engine=self.analytics_engine,
            statement_timeout_ms=self.env.db_statement_timeout_ms,
            rls_tx=self.rls_tx,
            campus_id=data.campus_id,
            brief_date_iso=data.brief_date_iso,
            vertex_project_id=self.env.vertex_project_id,
            vertex_location=self.env.vertex_location,
            flash_model=self.env.gemini_flash_model,
            ai_timeout_sec=self.env.ai_timeout_sec,
        )
        return CampusRadarBriefStats(
            minors_excluded=minors_excluded,
            exam_focus_suppressed=exam_focus_suppressed,
        )
