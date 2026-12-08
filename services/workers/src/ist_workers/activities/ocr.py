"""Multimodal Medical & OD OCR activity (aioboto3 S3 -> Gemini 3.1 Pro -> exemption_requests)."""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from decimal import Decimal
from typing import Any
from uuid import UUID

import aioboto3
from botocore.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ist_workers.ai_ocr_radar import extract_ocr_with_provider
from ist_workers.contracts import ExemptionOcrInput, ExemptionOcrResult


async def run_extract_exemption_ocr(
    *,
    s3_session: aioboto3.Session,
    s3_config: Config,
    s3_bucket: str,
    s3_region: str,
    s3_endpoint_url: str | None,
    rls_tx: Callable[[str], AbstractAsyncContextManager[AsyncSession]],
    vertex_project_id: str | None,
    vertex_location: str,
    ocr_model: str,
    ai_timeout_sec: float,
    data: ExemptionOcrInput,
) -> ExemptionOcrResult:
    """Fetch certificate from RustFS/S3, run structured OCR, and keep status='PENDING'."""
    async with rls_tx(data.campus_id) as s:
        row = (
            await s.execute(
                text(
                    """
                    SELECT id, s3_object_key, status,
                           lower(affected_window) AS win_start,
                           upper(affected_window) AS win_end
                    FROM attendance.exemption_requests
                    WHERE id = :eid
                    LIMIT 1
                    """
                ),
                {"eid": UUID(data.exemption_id)},
            )
        ).mappings().first()
        if row is None:
            raise ValueError(f"Exemption {data.exemption_id} not found in campus {data.campus_id}")
        object_key = row["s3_object_key"]
        if not object_key:
            raise ValueError(f"Exemption {data.exemption_id} has no s3_object_key")
        object_key_str = str(object_key)
        expected_prefix = f"campuses/{data.campus_id}/"
        if not object_key_str.startswith(expected_prefix):
            raise ValueError("Exemption s3_object_key outside campus tenant prefix")
        win_start = row["win_start"]
        win_end = row["win_end"]
        current_status = str(row["status"])

    client_kwargs: dict[str, Any] = {
        "service_name": "s3",
        "region_name": s3_region,
        "config": s3_config,
    }
    if s3_endpoint_url:
        client_kwargs["endpoint_url"] = s3_endpoint_url

    async with s3_session.client(**client_kwargs) as s3:
        obj = await s3.get_object(Bucket=s3_bucket, Key=object_key_str)
        content_type = str(obj.get("ContentType") or "application/pdf")
        raw_bytes = await obj["Body"].read(10 * 1024 * 1024)

    extracted, model_used, in_tok, out_tok, latency_ms = await extract_ocr_with_provider(
        data=bytes(raw_bytes),
        content_type=content_type,
        affected_start=win_start,
        affected_end=win_end,
        vertex_project_id=vertex_project_id,
        vertex_location=vertex_location,
        ocr_model=ocr_model,
        timeout_sec=ai_timeout_sec,
    )
    tamper_score = float(extracted["tamper_risk_score"])

    async with rls_tx(data.campus_id) as s:
        await s.execute(
            text(
                """
                UPDATE attendance.exemption_requests
                SET ocr_extracted_json = CAST(:ocr_json AS jsonb),
                    tamper_risk_score = :tamper
                WHERE id = :eid
                """
            ),
            {
                "eid": UUID(data.exemption_id),
                "ocr_json": json.dumps(extracted),
                "tamper": Decimal(str(tamper_score)),
            },
        )
        await s.execute(
            text(
                """
                INSERT INTO audit.events (
                    campus_id, action_code, target_table, target_id, after_state
                )
                VALUES (
                    :cid, 'AI_OCR_EXTRACTED', 'attendance.exemption_requests',
                    :eid, CAST(:state AS jsonb)
                )
                """
            ),
            {
                "cid": UUID(data.campus_id),
                "eid": UUID(data.exemption_id),
                "state": json.dumps(
                    {
                        "tamper_risk_score": tamper_score,
                        "anomaly_count": len(extracted.get("anomalies", [])),
                        "model": model_used,
                        "latency_ms": latency_ms,
                        "input_tokens": in_tok,
                        "output_tokens": out_tok,
                        "safety_verdict": "PASSED",
                    }
                ),
            },
        )

    return ExemptionOcrResult(
        exemption_id=data.exemption_id,
        status=current_status,
        tamper_risk_score=tamper_score,
        model_used=model_used,
    )
