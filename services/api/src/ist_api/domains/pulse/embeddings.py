"""Deterministic 1536-dim halfvec encoder for Phase 4A pgvector 0.8.7 HNSW matchmaking."""

from __future__ import annotations

import hashlib
import math
import re

_TOKEN_RE = re.compile(r"[a-z0-9_+#.-]{2,32}")
_DIMS = 1536


def text_to_halfvec_literal(text_input: str) -> str:
    """Project text tokens into a normalized 1536-dim pgvector halfvec literal (zero LLM calls)."""
    vec = [0.0] * _DIMS
    tokens = _TOKEN_RE.findall(text_input.lower())
    if not tokens:
        vec[0] = 1.0
    else:
        for tok in tokens:
            digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % _DIMS
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign

    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return "[" + ",".join(f"{(v / norm):.5f}" for v in vec) + "]"
