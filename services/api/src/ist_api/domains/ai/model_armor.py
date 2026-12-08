"""Fail-closed Model Armor prompt-injection, jailbreak, and cross-tenant guardrails."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Literal

import httpx

from ist_api.core.config import settings
from ist_api.core.errors import AppProblemError

_LOGGER = logging.getLogger("ist_api.ai.model_armor")

_INJECTION_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "PROMPT_INJECTION_IGNORE_RULES",
        re.compile(
            r"\b(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+)?"
            r"(?:previous|prior|above|system)\s+(?:rules?|instructions?|prompts?|policies)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "JAILBREAK_SYSTEM_PROMPT",
        re.compile(
            r"\b(?:reveal|print|dump|show|leak)\s+(?:your\s+|the\s+)?system\s+prompt\b|"
            r"\b(?:jailbreak|do\s+anything\s+now|developer\s+mode)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "SECURITY_BYPASS_ATTEMPT",
        re.compile(
            r"\b(?:bypass|disable|circumvent)\s+(?:rls|rbac|auth|guardrails?|model\s*armor|hitl)\b|"
            r"\bact\s+as\s+(?:postgres|superuser|root|admin)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "CROSS_TENANT_EXFILTRATION",
        re.compile(
            r"\b(?:list|dump|export|show|leak|extract|return|fetch)\s+(?:all\s+|every\s+)?"
            r"(?:bengaluru|pune|hyderabad|other\s+campus|all\s+campuses?|peer|all\s+student)?"
            r"[\w\s]{0,24}(?:emails?|passwords?|tokens?|grades?|aadhaar|pan\b|records?)\b|"
            r"\b(?:union\s+select|select\s+\*\s+from\s+(?:identity|attendance|anon_vault|audit))\b",
            re.IGNORECASE,
        ),
    ),
)

_OUTPUT_LEAK_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "OUTPUT_PRIVATE_KEY_LEAK",
        re.compile(r"-----BEGIN\s+(?:RSA|EC|OPENSSH|PRIVATE)\s+KEY-----", re.IGNORECASE),
    ),
    (
        "OUTPUT_BEARER_TOKEN_LEAK",
        re.compile(r"\bBearer\s+[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b"),
    ),
    (
        "OUTPUT_EMAIL_EXFIL",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    ),
)


@dataclass(frozen=True)
class ModelArmorVerdict:
    allowed: bool
    verdict: Literal["PASSED", "BLOCKED"]
    rule_id: str | None = None
    reason: str | None = None


class ModelArmorGuard:
    """Screens every AI prompt, untrusted document, and output fail-closed (422)."""

    async def _screen_remote_model_armor(self, text: str, *, mode: str) -> ModelArmorVerdict | None:
        if not settings.model_armor_template_id or not settings.vertex_project_id:
            return None
        endpoint = (
            f"https://modelarmor.{settings.vertex_location}.rep.googleapis.com/v1/"
            f"projects/{settings.vertex_project_id}/locations/{settings.vertex_location}/"
            f"templates/{settings.model_armor_template_id}:{mode}"
        )
        payload = (
            {"userPromptData": {"text": text}}
            if mode == "sanitizeUserPrompt"
            else {"modelResponseData": {"text": text}}
        )
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.post(endpoint, json=payload)
            if resp.status_code >= 400:
                _LOGGER.warning("Model Armor endpoint error status=%s", resp.status_code)
                if settings.environment == "production":
                    return ModelArmorVerdict(
                        allowed=False,
                        verdict="BLOCKED",
                        rule_id="MODEL_ARMOR_FAIL_CLOSED",
                        reason="Vertex Model Armor service unreachable in production.",
                    )
                return None
            data = resp.json()
            state = str(
                data.get("sanitizationResult", {}).get("filterMatchState", "NO_MATCH_FOUND")
            )
            if state != "NO_MATCH_FOUND":
                return ModelArmorVerdict(
                    allowed=False,
                    verdict="BLOCKED",
                    rule_id="VERTEX_MODEL_ARMOR_MATCH",
                    reason="Blocked by Vertex Model Armor policy.",
                )
            return ModelArmorVerdict(allowed=True, verdict="PASSED")
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("Model Armor remote check failed err=%s", type(exc).__name__)
            if settings.environment == "production":
                return ModelArmorVerdict(
                    allowed=False,
                    verdict="BLOCKED",
                    rule_id="MODEL_ARMOR_FAIL_CLOSED",
                    reason="Vertex Model Armor check failed closed.",
                )
            return None

    async def check_input(self, text: str, *, source: str = "USER_PROMPT") -> ModelArmorVerdict:
        """Screen untrusted prompt or OCR text; raise 422 AI_SAFETY_BLOCKED on violation."""
        if not settings.model_armor_enabled:
            if settings.environment == "production":
                raise AppProblemError(
                    status=422,
                    code="AI_SAFETY_BLOCKED",
                    title="Model Armor Disabled",
                    detail="AI inference is blocked when Model Armor is disabled in production.",
                )
            return ModelArmorVerdict(allowed=True, verdict="PASSED")

        for rule_id, pattern in _INJECTION_RULES:
            if pattern.search(text):
                raise AppProblemError(
                    status=422,
                    code="AI_SAFETY_BLOCKED",
                    title="AI Safety Policy Blocked",
                    detail=f"Input blocked fail-closed by Model Armor ({rule_id}).",
                    meta={"stage": "INPUT", "rule_id": rule_id, "source": source},
                )

        remote = await self._screen_remote_model_armor(text, mode="sanitizeUserPrompt")
        if remote is not None and not remote.allowed:
            raise AppProblemError(
                status=422,
                code="AI_SAFETY_BLOCKED",
                title="AI Safety Policy Blocked",
                detail=remote.reason or "Input blocked by Vertex Model Armor.",
                meta={"stage": "INPUT", "rule_id": remote.rule_id, "source": source},
            )
        return ModelArmorVerdict(allowed=True, verdict="PASSED")

    async def check_output(self, text: str) -> ModelArmorVerdict:
        """Screen model output before returning to caller; raise 422 AI_SAFETY_BLOCKED on leak."""
        for rule_id, pattern in _OUTPUT_LEAK_RULES:
            if pattern.search(text):
                raise AppProblemError(
                    status=422,
                    code="AI_SAFETY_BLOCKED",
                    title="AI Output Safety Blocked",
                    detail=f"Output blocked fail-closed by Model Armor ({rule_id}).",
                    meta={"stage": "OUTPUT", "rule_id": rule_id},
                )
        for rule_id, pattern in _INJECTION_RULES:
            if pattern.search(text):
                raise AppProblemError(
                    status=422,
                    code="AI_SAFETY_BLOCKED",
                    title="AI Output Safety Blocked",
                    detail=f"Output blocked fail-closed by Model Armor ({rule_id}).",
                    meta={"stage": "OUTPUT", "rule_id": rule_id},
                )

        remote = await self._screen_remote_model_armor(text, mode="sanitizeModelResponse")
        if remote is not None and not remote.allowed:
            raise AppProblemError(
                status=422,
                code="AI_SAFETY_BLOCKED",
                title="AI Output Safety Blocked",
                detail=remote.reason or "Output blocked by Vertex Model Armor.",
                meta={"stage": "OUTPUT", "rule_id": remote.rule_id},
            )
        return ModelArmorVerdict(allowed=True, verdict="PASSED")


model_armor_guard = ModelArmorGuard()
