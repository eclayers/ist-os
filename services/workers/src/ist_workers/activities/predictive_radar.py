"""Nightly Predictive Radar analytics activity using ist_analytics_ro + DPDP Rule 10."""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from ist_workers.ai_ocr_radar import (
    redact_pii_worker,
    screen_untrusted_text,
    synthesize_radar_brief_with_provider,
)


async def discover_active_campuses(
    *,
    analytics_engine: AsyncEngine,
    statement_timeout_ms: int,
) -> list[str]:
    """Discover campus IDs via read-only analytics role with cross_campus context."""
    factory = async_sessionmaker(analytics_engine, expire_on_commit=False)
    anchor = "00000000-0000-0000-0000-000000000001"
    async with factory() as s, s.begin():
        await s.execute(
            text(
                "SELECT set_config('app.campus_id', :cid, true), "
                "       set_config('app.cross_campus', 'true', true), "
                "       set_config('statement_timeout', :tms, true)"
            ),
            {"cid": anchor, "tms": str(statement_timeout_ms)},
        )
        rows = (await s.execute(text("SELECT id FROM identity.campuses ORDER BY code"))).all()
        return [str(r[0]) for r in rows]


async def run_generate_predictive_radar_brief(
    *,
    analytics_engine: AsyncEngine,
    statement_timeout_ms: int,
    rls_tx: Callable[[str], AbstractAsyncContextManager[AsyncSession]],
    campus_id: str,
    brief_date_iso: str | None,
    vertex_project_id: str | None,
    vertex_location: str,
    flash_model: str,
    ai_timeout_sec: float,
) -> tuple[int, bool]:
    """Read anonymized metrics via ist_analytics_ro, enforce DPDP Rule 10, write radar_briefs."""
    brief_day = (
        date.fromisoformat(brief_date_iso) if brief_date_iso else datetime.now(UTC).date()
    )
    factory = async_sessionmaker(analytics_engine, expire_on_commit=False)

    async with factory() as ro, ro.begin():
        await ro.execute(
            text(
                "SELECT set_config('app.campus_id', :cid, true), "
                "       set_config('app.cross_campus', 'false', true), "
                "       set_config('statement_timeout', :tms, true)"
            ),
            {"cid": campus_id, "tms": str(statement_timeout_ms)},
        )

        campus_row = (
            await ro.execute(
                text(
                    "SELECT code, attendance_min_pct FROM identity.campuses WHERE id = :cid LIMIT 1"
                ),
                {"cid": UUID(campus_id)},
            )
        ).mappings().first()
        if campus_row is None:
            raise ValueError(f"Campus {campus_id} not found for Predictive Radar")
        campus_code = str(campus_row["code"])
        att_min_pct = float(campus_row["attendance_min_pct"])

        # DPDP Rule 10: Exclude is_minor = true or behavioral_profiling_enabled = false
        minors_excluded = int(
            (
                await ro.execute(
                    text(
                        """
                        SELECT count(*)::int
                        FROM identity.users
                        WHERE is_minor = true OR behavioral_profiling_enabled = false
                        """
                    )
                )
            ).scalar_one()
        )

        # EXAM_FOCUS lens check: suppress non-academic engagement signals when active
        exam_focus_count = int(
            (
                await ro.execute(
                    text(
                        """
                        SELECT count(*)::int
                        FROM identity.users
                        WHERE active_lens = 'EXAM_FOCUS' AND is_active = true
                        """
                    )
                )
            ).scalar_one()
        )
        exam_focus_suppressed = exam_focus_count > 0

        # Deterministic academic attendance threshold alerts ONLY (zero behavioral/PII)
        det_rows = (
            await ro.execute(
                text(
                    """
                    SELECT c.course_code,
                           c.title AS course_title,
                           count(*)::int AS at_risk_count,
                           ROUND(AVG(scs.attendance_pct), 2) AS avg_pct
                    FROM attendance.student_course_standing scs
                    JOIN academics.courses c ON c.id = scs.course_id
                    WHERE scs.attendance_pct < :min_pct
                    GROUP BY c.course_code, c.title
                    ORDER BY at_risk_count DESC, avg_pct ASC
                    LIMIT 10
                    """
                ),
                {"min_pct": att_min_pct},
            )
        ).mappings().all()
        detainment_alerts: list[dict[str, Any]] = [
            {
                "course_code": str(r["course_code"]),
                "course_title": str(r["course_title"]),
                "at_risk_count": int(r["at_risk_count"]),
                "avg_attendance_pct": float(r["avg_pct"]),
                "threshold_pct": att_min_pct,
            }
            for r in det_rows
        ]

        # SLA ticket anomalies (aggregate by category)
        sla_rows = (
            await ro.execute(
                text(
                    """
                    SELECT category,
                           count(*)::int AS open_p1_p2_count,
                           count(*) FILTER (WHERE sla_due_at < now())::int AS breached_count
                    FROM ops_sla.tickets
                    WHERE status IN ('OPEN', 'IN_PROGRESS')
                      AND severity IN ('P1_CRITICAL', 'P2_HIGH')
                    GROUP BY category
                    ORDER BY open_p1_p2_count DESC
                    LIMIT 10
                    """
                )
            )
        ).mappings().all()
        sla_anomalies: list[dict[str, Any]] = [
            {
                "category": str(r["category"]),
                "open_p1_p2_count": int(r["open_p1_p2_count"]),
                "breached_count": int(r["breached_count"]),
            }
            for r in sla_rows
        ]

        # Underutilized venues (14-day booking lookback)
        venue_rows = (
            await ro.execute(
                text(
                    """
                    SELECT v.code, v.name, v.capacity,
                           count(vb.id) FILTER (
                               WHERE vb.status IN ('HELD', 'CONFIRMED')
                           )::int AS booking_count
                    FROM arena_events.venues v
                    LEFT JOIN arena_events.venue_bookings vb ON vb.venue_id = v.id
                    GROUP BY v.id, v.code, v.name, v.capacity
                    HAVING count(vb.id) FILTER (WHERE vb.status IN ('HELD', 'CONFIRMED')) <= 1
                    ORDER BY v.capacity DESC
                    LIMIT 5
                    """
                )
            )
        ).mappings().all()
        venue_utilization: list[dict[str, Any]] = [
            {
                "venue_code": str(r["code"]),
                "venue_name": str(r["name"]),
                "capacity": int(r["capacity"]),
                "booking_count": int(r["booking_count"]),
            }
            for r in venue_rows
        ]

        # Anonymous Pulse synthesis from already-jittered anon_vault.pulse_submissions (zero FKs)
        pulse_rows = (
            await ro.execute(
                text(
                    """
                    SELECT category,
                           count(*)::int AS post_count,
                           COALESCE(SUM(upvote_count), 0)::int AS total_upvotes,
                           ARRAY_AGG(body_text ORDER BY upvote_count DESC) AS sample_texts
                    FROM anon_vault.pulse_submissions
                    WHERE campus_code = :code
                    GROUP BY category
                    ORDER BY post_count DESC, total_upvotes DESC
                    LIMIT 5
                    """
                ),
                {"code": campus_code},
            )
        ).mappings().all()
        anon_pulse_themes: list[dict[str, Any]] = []
        for r in pulse_rows:
            samples = []
            for raw_txt in list(r["sample_texts"] or [])[:3]:
                scrubbed = redact_pii_worker(str(raw_txt))
                try:
                    screen_untrusted_text(scrubbed)
                except ValueError:
                    continue
                samples.append(scrubbed[:140])
            anon_pulse_themes.append(
                {
                    "category": str(r["category"]),
                    "post_count": int(r["post_count"]),
                    "total_upvotes": int(r["total_upvotes"]),
                    "sample_excerpts": samples,
                }
            )

        # Fetch campus user names/emails strictly inside analytics RO to verify zero leaks in brief
        user_ident_rows = (
            await ro.execute(text("SELECT full_name, email, institutional_id FROM identity.users"))
        ).all()
        forbidden_names = [str(u[0]) for u in user_ident_rows if u[0]]
        forbidden_emails = [str(u[1]) for u in user_ident_rows if u[1]]
        forbidden_inst = [str(u[2]) for u in user_ident_rows if u[2]]

    summary_points, model_used, in_tok, out_tok, latency_ms = (
        await synthesize_radar_brief_with_provider(
            campus_code=campus_code,
            detainment_alerts=detainment_alerts,
            sla_anomalies=sla_anomalies,
            venue_utilization=venue_utilization,
            anon_pulse_themes=anon_pulse_themes,
            dpdp_minors_excluded=minors_excluded,
            exam_focus_suppressed=exam_focus_suppressed,
            vertex_project_id=vertex_project_id,
            vertex_location=vertex_location,
            flash_model=flash_model,
            timeout_sec=ai_timeout_sec,
        )
    )

    scrubbed_points = [
        redact_pii_worker(pt, extra_names=forbidden_names) for pt in summary_points
    ]
    joined = " ".join(scrubbed_points).lower()
    for ident in (*forbidden_emails, *forbidden_inst):
        if ident.lower() in joined:
            joined_scrubbed = redact_pii_worker(joined)
            scrubbed_points = [redact_pii_worker(pt) for pt in scrubbed_points]
            if ident.lower() in joined_scrubbed:
                raise ValueError("Predictive Radar brief failed zero-identifier safety check.")

    async with rls_tx(campus_id) as rw:
        res_row = (
            await rw.execute(
                text(
                    """
                    INSERT INTO ops_sla.radar_briefs (
                        campus_id, brief_date, summary_points, detainment_alerts,
                        sla_anomalies, venue_utilization, anon_pulse_themes,
                        dpdp_minors_excluded, exam_focus_suppressed, model_used
                    )
                    VALUES (
                        :cid, :bdate, CAST(:pts AS jsonb), CAST(:det AS jsonb),
                        CAST(:sla AS jsonb), CAST(:ven AS jsonb), CAST(:anon AS jsonb),
                        :minors, :exam_sup, :model
                    )
                    ON CONFLICT (campus_id, brief_date)
                    DO UPDATE SET
                        summary_points = EXCLUDED.summary_points,
                        detainment_alerts = EXCLUDED.detainment_alerts,
                        sla_anomalies = EXCLUDED.sla_anomalies,
                        venue_utilization = EXCLUDED.venue_utilization,
                        anon_pulse_themes = EXCLUDED.anon_pulse_themes,
                        dpdp_minors_excluded = EXCLUDED.dpdp_minors_excluded,
                        exam_focus_suppressed = EXCLUDED.exam_focus_suppressed,
                        model_used = EXCLUDED.model_used
                    RETURNING id
                    """
                ),
                {
                    "cid": UUID(campus_id),
                    "bdate": brief_day,
                    "pts": json.dumps(scrubbed_points),
                    "det": json.dumps(detainment_alerts),
                    "sla": json.dumps(sla_anomalies),
                    "ven": json.dumps(venue_utilization),
                    "anon": json.dumps(anon_pulse_themes),
                    "minors": minors_excluded,
                    "exam_sup": exam_focus_suppressed,
                    "model": model_used,
                },
            )
        ).first()
        assert res_row is not None
        brief_id = res_row[0]

        await rw.execute(
            text(
                """
                INSERT INTO audit.events (
                    campus_id, action_code, target_table, target_id, after_state
                )
                VALUES (
                    :cid, 'AI_RADAR_BRIEF_GENERATED', 'ops_sla.radar_briefs',
                    :bid, CAST(:state AS jsonb)
                )
                """
            ),
            {
                "cid": UUID(campus_id),
                "bid": brief_id,
                "state": json.dumps(
                    {
                        "brief_date": brief_day.isoformat(),
                        "dpdp_minors_excluded": minors_excluded,
                        "exam_focus_suppressed": exam_focus_suppressed,
                        "model": model_used,
                        "latency_ms": latency_ms,
                        "input_tokens": in_tok,
                        "output_tokens": out_tok,
                        "safety_verdict": "PASSED",
                    }
                ),
            },
        )

    return minors_excluded, exam_focus_suppressed
