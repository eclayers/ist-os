"""GeminiProvider protocol, Vertex AI Mumbai (asia-south1) & local deterministic adapter."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol, runtime_checkable

from google import genai
from google.genai import types as genai_types
from pydantic import BaseModel

from ist_api.core.config import settings
from ist_api.domains.ai.schemas import OcrExtractionPayload
from ist_api.domains.pulse.embeddings import text_to_halfvec_literal


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class ProviderResult[T]:
    value: T
    model_used: str
    usage: TokenUsage
    latency_ms: int


class CopilotIntentPlan(BaseModel):
    intent: Literal[
        "COPILOT_CAPABILITIES",
        "SAFE_BUNK_TELEMETRY",
        "POLICY_RAG_QA",
        "FIND_FREE_VENUES",
        "VENUE_BOOKING",
        "OD_EXEMPTION",
        "SLA_TICKET",
        "ACTION_BROADCAST",
    ]
    venue_code: str | None = None
    event_title: str | None = None
    event_scope: Literal[
        "CLUB_MEETUP",
        "HACKATHON",
        "FLAGSHIP_FEST",
        "ACADEMIC_SEMINAR",
        "CROSS_CAMPUS",
    ] = "ACADEMIC_SEMINAR"
    start_iso: str | None = None
    end_iso: str | None = None
    ticket_category: Literal["LAB_HARDWARE", "HOSTEL", "MESS", "NETWORK", "ACADEMIC"] = (
        "LAB_HARDWARE"
    )
    ticket_severity: Literal["P1_CRITICAL", "P2_HIGH", "P3_STANDARD"] = "P2_HIGH"
    ticket_title: str | None = None
    ticket_description: str | None = None
    broadcast_title: str | None = None
    broadcast_body: str | None = None
    exemption_type: Literal["EVENT_OD", "MEDICAL_LEAVE", "NISP_FOUNDER"] = "EVENT_OD"
    min_capacity: int = 30
    rag_query: str | None = None


@runtime_checkable
class GeminiProvider(Protocol):
    """Protocol for VertexGeminiProvider (Mumbai) and DeterministicLocalGeminiProvider."""

    @property
    def is_vertex_backed(self) -> bool: ...

    async def classify_intent(self, redacted_query: str) -> ProviderResult[CopilotIntentPlan]: ...

    async def synthesize_rag_answer(
        self,
        *,
        redacted_query: str,
        context_chunks: list[dict[str, str]],
    ) -> ProviderResult[str]: ...

    async def extract_medical_ocr(
        self,
        *,
        data: bytes,
        content_type: str,
        affected_start: datetime,
        affected_end: datetime,
    ) -> ProviderResult[OcrExtractionPayload]: ...

    async def embed_text(self, text_input: str) -> str: ...


_CAPABILITY_EXACT_QUERIES: frozenset[str] = frozenset(
    {
        "help",
        "help me",
        "commands",
        "capabilities",
        "what can you do",
        "what can ai do",
        "what ai can do",
        "what can the ai do",
        "what does the ai do",
        "what do you do",
        "how can you help",
        "how do you work",
        "copilot help",
        "ai help",
        "show capabilities",
        "list capabilities",
    }
)
_CAPABILITY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\bwhat\s+(?:can|does)\s+(?:you|this\s+ai|ai|the\s+ai|copilot|the\s+copilot)\s+do\b"
    ),
    re.compile(
        r"\bwhat\s+(?:are\s+)?(?:your|copilot|ai)\s+(?:capabilities|commands|features|skills|actions)\b"
    ),
    re.compile(r"^(?:help|commands|capabilities)(?:\s+please)?$"),
    re.compile(
        r"^(?:show|list)\s+(?:my\s+|available\s+)?(?:ai\s+|copilot\s+)?(?:commands|capabilities|actions)$"
    ),
)


def is_capability_help_query(query: str) -> bool:
    """Return True strictly for meta/help/capability queries about Copilot itself."""
    cleaned = re.sub(r"[^a-z0-9\s]", " ", query.lower())
    normalized = " ".join(cleaned.split())
    if not normalized:
        return False
    if normalized in _CAPABILITY_EXACT_QUERIES:
        return True
    return any(pattern.search(normalized) for pattern in _CAPABILITY_PATTERNS)


def _next_weekday_dt(target_weekday: int, hour: int, minute: int = 0) -> datetime:
    now = datetime.now(UTC)
    days_ahead = (target_weekday - now.weekday()) % 7
    if days_ahead == 0:
        days_ahead = 7
    dt = (now + timedelta(days=days_ahead)).replace(
        hour=hour, minute=minute, second=0, microsecond=0
    )
    return dt


class VertexGeminiProvider:
    """Official google-genai SDK pinned strictly to Vertex AI asia-south1 (Mumbai)."""

    def __init__(
        self,
        *,
        project_id: str,
        location: str,
        flash_model: str,
        ocr_model: str,
        embedding_model: str,
    ) -> None:
        if location != "asia-south1":
            raise ValueError(
                f"Vertex AI region '{location}' violates India data residency (asia-south1 only)."
            )
        if not project_id.strip():
            raise ValueError("IST_VERTEX_PROJECT_ID must be non-empty for VertexGeminiProvider.")
        self._project_id = project_id
        self._location = location
        self._flash_model = flash_model
        self._ocr_model = ocr_model
        self._embedding_model = embedding_model
        self._client = genai.Client(
            vertexai=True,
            project=project_id,
            location="asia-south1",
            http_options=genai_types.HttpOptions(timeout=int(settings.ai_timeout_sec * 1000)),
        )

    @property
    def is_vertex_backed(self) -> bool:
        return True

    def _extract_usage(self, response: Any) -> TokenUsage:
        meta = getattr(response, "usage_metadata", None)
        return TokenUsage(
            input_tokens=int(getattr(meta, "prompt_token_count", 0) or 0),
            output_tokens=int(getattr(meta, "candidates_token_count", 0) or 0),
        )

    def _build_generate_config(
        self,
        *,
        response_schema: type[BaseModel] | None = None,
    ) -> genai_types.GenerateContentConfig:
        """Build a Vertex AI-compatible GenerateContentConfig (no Developer-API-only `store`)."""
        if response_schema is not None:
            return genai_types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=response_schema,
                temperature=0.0,
                labels={"residency": "asia-south1", "zero_retention": "true"},
            )
        return genai_types.GenerateContentConfig(
            temperature=0.0,
            labels={"residency": "asia-south1", "zero_retention": "true"},
        )

    async def classify_intent(self, redacted_query: str) -> ProviderResult[CopilotIntentPlan]:
        t0 = time.perf_counter()
        prompt = (
            "Classify the campus OS request into an intent and structured arguments. "
            "Never invent user IDs or bypass permissions.\n"
            f"Request: {redacted_query}"
        )
        resp = await self._client.aio.models.generate_content(
            model=self._flash_model,
            contents=prompt,
            config=self._build_generate_config(response_schema=CopilotIntentPlan),
        )
        plan = CopilotIntentPlan.model_validate_json(resp.text or "{}")
        return ProviderResult(
            value=plan,
            model_used=self._flash_model,
            usage=self._extract_usage(resp),
            latency_ms=int((time.perf_counter() - t0) * 1000),
        )

    async def synthesize_rag_answer(
        self,
        *,
        redacted_query: str,
        context_chunks: list[dict[str, str]],
    ) -> ProviderResult[str]:
        t0 = time.perf_counter()
        formatted = "\n\n".join(
            f"[{c['ordinance_ref']}] ({c['section_title']}): {c['content_text']}"
            for c in context_chunks
        )
        prompt = (
            "Answer ONLY using the provided campus ordinance excerpts. "
            "Every factual claim MUST cite the exact [Ordinance §ID] tag. "
            "If the answer is not explicitly in the excerpts, respond verbatim: "
            "'Not found in campus handbook.'\n\n"
            f"Excerpts:\n{formatted}\n\nQuestion: {redacted_query}"
        )
        resp = await self._client.aio.models.generate_content(
            model=self._flash_model,
            contents=prompt,
            config=self._build_generate_config(),
        )
        return ProviderResult(
            value=(resp.text or "Not found in campus handbook.").strip(),
            model_used=self._flash_model,
            usage=self._extract_usage(resp),
            latency_ms=int((time.perf_counter() - t0) * 1000),
        )

    async def extract_medical_ocr(
        self,
        *,
        data: bytes,
        content_type: str,
        affected_start: datetime,
        affected_end: datetime,
    ) -> ProviderResult[OcrExtractionPayload]:
        t0 = time.perf_counter()
        prompt = (
            "Extract medical/OD certificate fields strictly matching the JSON schema. "
            "Do not output patient PII beyond clinic_name and doctor_name. "
            f"Compare dates against requested leave window {affected_start.date().isoformat()} "
            f"to {affected_end.date().isoformat()} and score tamper_risk_score (0.0 to 1.0)."
        )
        part = genai_types.Part.from_bytes(data=data, mime_type=content_type)
        resp = await self._client.aio.models.generate_content(
            model=self._ocr_model,
            contents=[prompt, part],
            config=self._build_generate_config(response_schema=OcrExtractionPayload),
        )
        parsed = OcrExtractionPayload.model_validate_json(resp.text or "{}")
        return ProviderResult(
            value=parsed,
            model_used=self._ocr_model,
            usage=self._extract_usage(resp),
            latency_ms=int((time.perf_counter() - t0) * 1000),
        )

    async def embed_text(self, text_input: str) -> str:
        resp = await self._client.aio.models.embed_content(
            model=self._embedding_model,
            contents=text_input,
            config=genai_types.EmbedContentConfig(output_dimensionality=1536),
        )
        embeddings = getattr(resp, "embeddings", None) or []
        if not embeddings or not getattr(embeddings[0], "values", None):
            return text_to_halfvec_literal(text_input)
        vals = [float(v) for v in embeddings[0].values]
        return "[" + ",".join(f"{v:.5f}" for v in vals) + "]"


class DeterministicLocalGeminiProvider:
    """Zero-network deterministic provider used when IST_VERTEX_PROJECT_ID is unset."""

    def __init__(self, *, flash_model: str, ocr_model: str) -> None:
        self._flash_model = f"{flash_model}-local"
        self._ocr_model = f"{ocr_model}-local"

    @property
    def is_vertex_backed(self) -> bool:
        return False

    async def classify_intent(self, redacted_query: str) -> ProviderResult[CopilotIntentPlan]:
        t0 = time.perf_counter()
        q = redacted_query.strip()
        ql = q.lower()

        if is_capability_help_query(q):
            plan = CopilotIntentPlan(intent="COPILOT_CAPABILITIES")
        elif any(kw in ql for kw in ("safe bunk", "bunk margin", "my attendance", "safe-bunk")):
            plan = CopilotIntentPlan(intent="SAFE_BUNK_TELEMETRY")
        elif any(kw in ql for kw in ("free venue", "open room", "available hall", "find venue")):
            cap_match = re.search(r"\b(\d{2,4})\b", ql)
            plan = CopilotIntentPlan(
                intent="FIND_FREE_VENUES",
                min_capacity=int(cap_match.group(1)) if cap_match else 30,
            )
        elif any(kw in ql for kw in ("broadcast", "announce", "notify cohort", "campus-wide")):
            plan = CopilotIntentPlan(
                intent="ACTION_BROADCAST",
                broadcast_title=q[:120] if len(q) >= 5 else "Campus Action Broadcast",
                broadcast_body=q,
            )
        elif any(
            kw in ql
            for kw in ("ticket", "fault", "broken", "projector", "wifi", "hostel", "mess")
        ):
            sev: Literal["P1_CRITICAL", "P2_HIGH", "P3_STANDARD"] = "P2_HIGH"
            if "p1" in ql or "critical" in ql or "urgent" in ql:
                sev = "P1_CRITICAL"
            elif "p3" in ql or "minor" in ql:
                sev = "P3_STANDARD"
            cat: Literal["LAB_HARDWARE", "HOSTEL", "MESS", "NETWORK", "ACADEMIC"] = "LAB_HARDWARE"
            if "hostel" in ql:
                cat = "HOSTEL"
            elif "mess" in ql:
                cat = "MESS"
            elif "wifi" in ql or "network" in ql:
                cat = "NETWORK"
            elif "academic" in ql or "exam" in ql:
                cat = "ACADEMIC"
            venue_match = re.search(r"\b(AUDI-[A-Z0-9]+|LAB-[A-Z0-9]+|HALL-[A-Z0-9]+)\b", q, re.I)
            plan = CopilotIntentPlan(
                intent="SLA_TICKET",
                venue_code=venue_match.group(1).upper() if venue_match else None,
                ticket_category=cat,
                ticket_severity=sev,
                ticket_title=q[:160] if len(q) >= 5 else "Campus Operations Issue",
                ticket_description=f"Drafted via ⌘K Copilot: {q}",
            )
        elif any(kw in ql for kw in ("book ", "reserve ", "auditorium", "seminar hall")):
            venue_code = "AUDI-A"
            if "auditorium b" in ql or "audi-b" in ql:
                venue_code = "AUDI-B"
            elif "auditorium a" in ql or "audi-a" in ql:
                venue_code = "AUDI-A"
            else:
                v_match = re.search(r"\b(AUDI-[A-Z0-9]+)\b", q, re.I)
                if v_match:
                    venue_code = v_match.group(1).upper()
            hour = 16 if ("4 pm" in ql or "4pm" in ql or "16:00" in ql) else 10
            start_dt = _next_weekday_dt(4, hour)  # Next Friday
            end_dt = start_dt + timedelta(hours=2)
            plan = CopilotIntentPlan(
                intent="VENUE_BOOKING",
                venue_code=venue_code,
                event_title=q[:160] if len(q) >= 5 else f"Booking {venue_code}",
                event_scope="ACADEMIC_SEMINAR",
                start_iso=start_dt.isoformat(),
                end_iso=end_dt.isoformat(),
            )
        elif any(kw in ql for kw in ("od ", "on-duty", "on duty", "exemption", "nisp")):
            ex_type: Literal["EVENT_OD", "MEDICAL_LEAVE", "NISP_FOUNDER"] = (
                "NISP_FOUNDER" if "nisp" in ql else "EVENT_OD"
            )
            start_dt = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
            plan = CopilotIntentPlan(
                intent="OD_EXEMPTION",
                exemption_type=ex_type,
                start_iso=start_dt.isoformat(),
                end_iso=(start_dt + timedelta(hours=2)).isoformat(),
            )
        else:
            plan = CopilotIntentPlan(intent="POLICY_RAG_QA", rag_query=q)

        return ProviderResult(
            value=plan,
            model_used=self._flash_model,
            usage=TokenUsage(input_tokens=max(8, len(q) // 4), output_tokens=32),
            latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
        )

    async def synthesize_rag_answer(
        self,
        *,
        redacted_query: str,
        context_chunks: list[dict[str, str]],
    ) -> ProviderResult[str]:
        t0 = time.perf_counter()
        if not context_chunks:
            return ProviderResult(
                value="Not found in campus handbook.",
                model_used=self._flash_model,
                usage=TokenUsage(input_tokens=max(8, len(redacted_query) // 4), output_tokens=6),
                latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
            )
        top = context_chunks[0]
        ref = top["ordinance_ref"]
        answer = f"According to [{ref}], {top['content_text']}"
        return ProviderResult(
            value=answer,
            model_used=self._flash_model,
            usage=TokenUsage(input_tokens=max(16, len(redacted_query) // 4), output_tokens=48),
            latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
        )

    async def extract_medical_ocr(
        self,
        *,
        data: bytes,
        content_type: str,
        affected_start: datetime,
        affected_end: datetime,
    ) -> ProviderResult[OcrExtractionPayload]:
        t0 = time.perf_counter()
        decoded = data.decode("utf-8", errors="ignore")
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
        if (
            rest_to < affected_start.date().isoformat()
            or rest_from > affected_end.date().isoformat()
        ):
            anomalies.append("DATE_WINDOW_MISMATCH")
            tamper_score += 0.25

        payload = OcrExtractionPayload(
            clinic_name=clinic_name,
            doctor_name=doctor_name,
            rest_from=rest_from,
            rest_to=rest_to,
            tamper_risk_score=round(min(1.0, tamper_score), 3),
            anomalies=anomalies,
        )
        return ProviderResult(
            value=payload,
            model_used=self._ocr_model,
            usage=TokenUsage(input_tokens=max(24, len(data) // 16), output_tokens=42),
            latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
        )

    async def embed_text(self, text_input: str) -> str:
        return text_to_halfvec_literal(text_input)


def get_gemini_provider() -> GeminiProvider:
    """Return Mumbai Vertex AI provider when IST_VERTEX_PROJECT_ID is set, else local adapter."""
    if settings.vertex_project_id:
        return VertexGeminiProvider(
            project_id=settings.vertex_project_id,
            location=settings.vertex_location,
            flash_model=settings.gemini_flash_model,
            ocr_model=settings.gemini_ocr_model,
            embedding_model=settings.gemini_embedding_model,
        )
    return DeterministicLocalGeminiProvider(
        flash_model=settings.gemini_flash_model,
        ocr_model=settings.gemini_ocr_model,
    )
