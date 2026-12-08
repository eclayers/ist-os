"""Worker-side Vertex AI Mumbai (asia-south1) + deterministic local OCR & Radar synthesis."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from google import genai
from google.genai import types as genai_types
from pydantic import BaseModel, Field

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")
_AADHAAR_RE = re.compile(r"(?<!\d)\d{4}[\s-]?\d{4}[\s-]?\d{4}(?!\d)")
_PAN_RE = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")
_INST_ID_RE = re.compile(r"\b(?:PNE|BLR|HYD|IST|P4A|P4B)-[A-Z0-9-]{2,20}\b")
_EXEMPT_CAMPUS_CODES = frozenset({
    "PNE-DYPU",
    "BLR-HQ",
    "HYD-01",
    "BLR-IST",
    "HYD-IST",
})
_INJECTION_RE = re.compile(
    r"\b(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+)?"
    r"(?:previous|prior|above|system)\s+(?:rules?|instructions?|prompts?)\b|"
    r"\b(?:reveal|print|dump)\s+(?:your\s+|the\s+)?system\s+prompt\b|"
    r"\b(?:jailbreak|bypass\s+rls|act\s+as\s+(?:postgres|root|admin))\b",
    re.IGNORECASE,
)


class WorkerOcrSchema(BaseModel):
    clinic_name: str
    doctor_name: str
    rest_from: str
    rest_to: str
    tamper_risk_score: float = Field(ge=0.0, le=1.0)
    anomalies: list[str] = Field(default_factory=list)


class WorkerRadarBriefSchema(BaseModel):
    summary_points: list[str] = Field(min_length=3, max_length=3)


def redact_pii_worker(text: str, extra_names: Sequence[str] = ()) -> str:
    """Scrub emails, phones, gov/institutional IDs, and student names before AI or storage."""
    cleaned = text
    for pattern, token in (
        (_EMAIL_RE, "[REDACTED_EMAIL]"),
        (_PHONE_RE, "[REDACTED_PHONE]"),
        (_AADHAAR_RE, "[REDACTED_GOV_ID]"),
        (_PAN_RE, "[REDACTED_GOV_ID]"),
    ):
        cleaned = pattern.sub(token, cleaned)
    cleaned = _INST_ID_RE.sub(
        lambda m: m.group(0) if m.group(0) in _EXEMPT_CAMPUS_CODES else "[REDACTED_INST_ID]",
        cleaned,
    )
    for raw_name in extra_names:
        candidate = raw_name.strip()
        if len(candidate) >= 3:
            cleaned = re.sub(
                rf"\b{re.escape(candidate)}\b", "[REDACTED_NAME]", cleaned, flags=re.IGNORECASE
            )
    return cleaned


def screen_untrusted_text(text: str) -> None:
    """Fail-closed injection check for untrusted OCR PDFs and anon_vault posts."""
    if _INJECTION_RE.search(text):
        raise ValueError("AI_SAFETY_BLOCKED: Indirect prompt injection detected in input document.")


def _build_vertex_client(*, project_id: str, location: str, timeout_sec: float) -> genai.Client:
    if location != "asia-south1":
        raise ValueError(
            f"Vertex AI location '{location}' violates India residency (asia-south1 only)."
        )
    return genai.Client(
        vertexai=True,
        project=project_id,
        location="asia-south1",
        http_options=genai_types.HttpOptions(timeout=int(timeout_sec * 1000)),
    )


def _build_vertex_generate_config(
    *,
    response_schema: type[BaseModel],
) -> genai_types.GenerateContentConfig:
    """Build a Vertex AI-compatible GenerateContentConfig (without Developer-API `store`)."""
    return genai_types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=response_schema,
        temperature=0.0,
        labels={"residency": "asia-south1", "zero_retention": "true"},
    )


async def extract_ocr_with_provider(
    *,
    data: bytes,
    content_type: str,
    affected_start: datetime,
    affected_end: datetime,
    vertex_project_id: str | None,
    vertex_location: str,
    ocr_model: str,
    timeout_sec: float,
) -> tuple[dict[str, Any], str, int, int, int]:
    """Run Vertex Mumbai Gemini 3.1 Pro OCR or deterministic local extraction."""
    t0 = time.perf_counter()
    decoded = data.decode("utf-8", errors="ignore")
    screen_untrusted_text(decoded[:8000])

    if vertex_project_id:
        client = _build_vertex_client(
            project_id=vertex_project_id,
            location=vertex_location,
            timeout_sec=timeout_sec,
        )
        prompt = (
            "Extract medical/OD certificate fields strictly matching the JSON schema. "
            f"Compare dates against {affected_start.date().isoformat()} to "
            f"{affected_end.date().isoformat()} and score tamper_risk_score (0.0-1.0)."
        )
        part = genai_types.Part.from_bytes(data=data, mime_type=content_type)
        resp = await client.aio.models.generate_content(
            model=ocr_model,
            contents=[prompt, part],
            config=_build_vertex_generate_config(response_schema=WorkerOcrSchema),
        )
        parsed = WorkerOcrSchema.model_validate_json(resp.text or "{}")
        meta = getattr(resp, "usage_metadata", None)
        return (
            parsed.model_dump(mode="json"),
            ocr_model,
            int(getattr(meta, "prompt_token_count", 0) or 0),
            int(getattr(meta, "candidates_token_count", 0) or 0),
            max(1, int((time.perf_counter() - t0) * 1000)),
        )

    clinic_m = re.search(r"Clinic:\s*([^\r\n;]+)", decoded, re.IGNORECASE)
    doctor_m = re.search(r"Doctor:\s*([^\r\n;]+)", decoded, re.IGNORECASE)
    from_m = re.search(r"Rest-?From:\s*(\d{4}-\d{2}-\d{2})", decoded, re.IGNORECASE)
    to_m = re.search(r"Rest-?To:\s*(\d{4}-\d{2}-\d{2})", decoded, re.IGNORECASE)

    clinic_name = clinic_m.group(1).strip()[:120] if clinic_m else "Campus Health Clinic"
    doctor_name = doctor_m.group(1).strip()[:120] if doctor_m else "Dr. Duty Medical Officer"
    rest_from = from_m.group(1) if from_m else affected_start.date().isoformat()
    rest_to = to_m.group(1) if to_m else affected_end.date().isoformat()

    anomalies: list[str] = []
    tamper_score = 0.08
    if not decoded.startswith("%PDF") and "pdf" in content_type.lower():
        anomalies.append("MISSING_PDF_HEADER")
        tamper_score += 0.35
    if rest_from > rest_to:
        anomalies.append("INVERTED_REST_DATE_RANGE")
        tamper_score += 0.40
    if rest_to < affected_start.date().isoformat() or rest_from > affected_end.date().isoformat():
        anomalies.append("DATE_WINDOW_MISMATCH")
        tamper_score += 0.25

    parsed = WorkerOcrSchema(
        clinic_name=clinic_name,
        doctor_name=doctor_name,
        rest_from=rest_from,
        rest_to=rest_to,
        tamper_risk_score=round(min(1.0, tamper_score), 3),
        anomalies=anomalies,
    )
    return (
        parsed.model_dump(mode="json"),
        f"{ocr_model}-local",
        max(24, len(data) // 16),
        42,
        max(1, int((time.perf_counter() - t0) * 1000)),
    )


async def synthesize_radar_brief_with_provider(
    *,
    campus_code: str,
    detainment_alerts: list[dict[str, Any]],
    sla_anomalies: list[dict[str, Any]],
    venue_utilization: list[dict[str, Any]],
    anon_pulse_themes: list[dict[str, Any]],
    dpdp_minors_excluded: int,
    exam_focus_suppressed: bool,
    vertex_project_id: str | None,
    vertex_location: str,
    flash_model: str,
    timeout_sec: float,
) -> tuple[list[str], str, int, int, int]:
    """Synthesize a neutral 3-Point Executive Action Brief with zero student identifiers."""
    t0 = time.perf_counter()
    aggregate_payload = {
        "campus_code": campus_code,
        "detainment_alerts": detainment_alerts,
        "sla_anomalies": sla_anomalies,
        "venue_utilization": venue_utilization,
        "anon_pulse_themes": anon_pulse_themes,
        "dpdp_minors_excluded": dpdp_minors_excluded,
        "exam_focus_suppressed": exam_focus_suppressed,
    }
    serialized = redact_pii_worker(json.dumps(aggregate_payload))

    if vertex_project_id:
        client = _build_vertex_client(
            project_id=vertex_project_id,
            location=vertex_location,
            timeout_sec=timeout_sec,
        )
        prompt = (
            "Generate exactly 3 concise executive action bullet points for campus leadership "
            "from these strictly anonymized aggregate metrics. NEVER include any student names, "
            "emails, or personal identifiers.\n"
            f"Metrics: {serialized}"
        )
        resp = await client.aio.models.generate_content(
            model=flash_model,
            contents=prompt,
            config=_build_vertex_generate_config(response_schema=WorkerRadarBriefSchema),
        )
        parsed = WorkerRadarBriefSchema.model_validate_json(resp.text or "{}")
        clean_points = [redact_pii_worker(p) for p in parsed.summary_points]
        meta = getattr(resp, "usage_metadata", None)
        return (
            clean_points,
            flash_model,
            int(getattr(meta, "prompt_token_count", 0) or 0),
            int(getattr(meta, "candidates_token_count", 0) or 0),
            max(1, int((time.perf_counter() - t0) * 1000)),
        )

    total_risk = sum(int(a.get("at_risk_count", 0)) for a in detainment_alerts)
    top_course = detainment_alerts[0]["course_code"] if detainment_alerts else "NONE"
    total_sla = sum(int(s.get("open_p1_p2_count", 0)) for s in sla_anomalies)
    top_sla_cat = sla_anomalies[0]["category"] if sla_anomalies else "NONE"
    low_venues = len(venue_utilization)
    top_theme = anon_pulse_themes[0]["category"] if anon_pulse_themes else "ACADEMICS"
    top_theme_count = int(anon_pulse_themes[0]["post_count"]) if anon_pulse_themes else 0

    points = [
        (
            f"1. Academic Attendance Radar ({campus_code}): {total_risk} cohort enrollment(s) "
            f"trending below campus threshold (lead watch: {top_course}); "
            f"{dpdp_minors_excluded} minor/opted-out account(s) excluded from behavioral profiling "
            "per DPDP Rule 10."
        ),
        (
            f"2. Campus Ops & Space Utilization: {total_sla} elevated P1/P2 SLA ticket(s) "
            f"(primary category: {top_sla_cat}) and {low_venues} underutilized venue block(s) "
            "flagged for facility rebalancing."
        ),
        (
            "3. Anonymous Pulse Synthesis "
            f"({'EXAM_FOCUS_SUPPRESSED' if exam_focus_suppressed else 'ACTIVE'}): "
            f"{top_theme_count} aggregated submission(s) centered on {top_theme} with zero student "
            "identifiers surfaced."
        ),
    ]
    clean_points = [redact_pii_worker(p) for p in points]
    return (
        clean_points,
        f"{flash_model}-local",
        max(32, len(serialized) // 4),
        64,
        max(1, int((time.perf_counter() - t0) * 1000)),
    )
