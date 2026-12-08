"""India DPDP Act PII redaction and zero-identifier verification helpers."""

from __future__ import annotations

import re
from collections.abc import Sequence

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


def _sub_inst_id(text: str) -> tuple[str, int]:
    count = 0

    def _repl(match: re.Match[str]) -> str:
        nonlocal count
        val = match.group(0)
        if val in _EXEMPT_CAMPUS_CODES:
            return val
        count += 1
        return "[REDACTED_INST_ID]"

    return _INST_ID_RE.sub(_repl, text), count


def redact_pii(text: str, extra_names: Sequence[str] = ()) -> tuple[str, int]:
    """Redact student names, emails, phone numbers, and government/institutional IDs."""
    redactions = 0
    cleaned = text

    for pattern, token in (
        (_EMAIL_RE, "[REDACTED_EMAIL]"),
        (_PHONE_RE, "[REDACTED_PHONE]"),
        (_AADHAAR_RE, "[REDACTED_GOV_ID]"),
        (_PAN_RE, "[REDACTED_GOV_ID]"),
    ):
        cleaned, count = pattern.subn(token, cleaned)
        redactions += count

    cleaned, inst_count = _sub_inst_id(cleaned)
    redactions += inst_count

    for raw_name in extra_names:
        candidate = raw_name.strip()
        if len(candidate) < 3:
            continue
        name_re = re.compile(rf"\b{re.escape(candidate)}\b", re.IGNORECASE)
        cleaned, count = name_re.subn("[REDACTED_NAME]", cleaned)
        redactions += count
        for part in candidate.split():
            if len(part) >= 4:
                part_re = re.compile(rf"\b{re.escape(part)}\b", re.IGNORECASE)
                cleaned, p_count = part_re.subn("[REDACTED_NAME]", cleaned)
                redactions += p_count

    return cleaned, redactions


def contains_student_identifiers(text: str, forbidden_values: Sequence[str] = ()) -> bool:
    """Return True if text still contains emails, phones, gov IDs, or any forbidden identifier."""
    if _EMAIL_RE.search(text) or _PHONE_RE.search(text) or _AADHAAR_RE.search(text):
        return True
    if _PAN_RE.search(text):
        return True
    lowered = text.lower()
    for val in forbidden_values:
        candidate = val.strip().lower()
        if len(candidate) >= 3 and candidate in lowered:
            return True
    return False
