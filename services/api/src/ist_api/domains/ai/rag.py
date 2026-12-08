"""Hybrid pgvector 0.8.7 halfvec(1536) HNSW + STORED tsvector RRF Policy RAG & pg_trgm fallback."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ist_api.domains.ai.circuit_breaker import AICircuitBreaker, AICircuitOpenError
from ist_api.domains.ai.model_armor import ModelArmorGuard
from ist_api.domains.ai.provider import GeminiProvider
from ist_api.domains.ai.redaction import redact_pii
from ist_api.domains.ai.schemas import RagCitation

_WORD_RE = re.compile(r"[a-z0-9]{3,24}")
_STOPWORDS = frozenset(
    {
        "what",
        "when",
        "where",
        "which",
        "who",
        "whom",
        "whose",
        "why",
        "how",
        "the",
        "for",
        "and",
        "are",
        "with",
        "that",
        "this",
        "from",
        "into",
        "about",
        "does",
        "can",
        "will",
        "campus",
        "policy",
        "rule",
        "rules",
        "tell",
        "please",
    }
)
_ORD_REF_RE = re.compile(r"\[([^\]]*Ordinance[^\]]*)\]")


@dataclass(frozen=True)
class RagSearchOutcome:
    grounded: bool
    answer_md: str
    citations: list[RagCitation]
    model_used: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    fallback_mode: bool


def _build_or_tsquery(query: str) -> tuple[str, list[str]]:
    tokens = [t for t in _WORD_RE.findall(query.lower()) if t not in _STOPWORDS]
    deduped = list(dict.fromkeys(tokens))[:10]
    if not deduped:
        raw_tokens = list(dict.fromkeys(_WORD_RE.findall(query.lower())))[:6]
        return (" | ".join(raw_tokens), raw_tokens)
    return (" | ".join(deduped), deduped)


def _extract_ordinance_ref(section_title: str, metadata: dict[str, Any], row_id: UUID) -> str:
    if isinstance(metadata.get("ordinance_ref"), str) and metadata["ordinance_ref"].strip():
        return str(metadata["ordinance_ref"]).strip()
    m = _ORD_REF_RE.search(section_title)
    if m:
        return m.group(1).strip()
    return f"Ordinance §{str(row_id)[:8]}"


async def hybrid_policy_rag_search(
    *,
    session: AsyncSession,
    provider: GeminiProvider,
    guard: ModelArmorGuard,
    breaker: AICircuitBreaker,
    query: str,
    caller_names: tuple[str, ...] = (),
    top_k: int = 5,
) -> RagSearchOutcome:
    """Execute hybrid halfvec HNSW (relaxed_order) + tsvector RRF search with 0.72 floor."""
    t0 = time.perf_counter()
    await guard.check_input(query, source="RAG_QUERY")
    redacted_query, _ = redact_pii(query, extra_names=caller_names)

    tsquery_expr, keywords = _build_or_tsquery(redacted_query)

    if breaker.is_open():
        return await pg_trgm_fallback_search(
            session=session,
            redacted_query=redacted_query,
            tsquery_expr=tsquery_expr,
            top_k=top_k,
            t0=t0,
        )

    try:
        qvec = await breaker.execute(lambda: provider.embed_text(redacted_query))
    except AICircuitOpenError:
        return await pg_trgm_fallback_search(
            session=session,
            redacted_query=redacted_query,
            tsquery_expr=tsquery_expr,
            top_k=top_k,
            t0=t0,
        )

    await session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))

    rows = (
        await session.execute(
            text(
                """
                WITH vec_hits AS (
                    SELECT id, source_type, section_title, content_text, metadata,
                           (1.0 - (embedding <=> CAST(:qvec AS halfvec))) AS cosine_sim,
                           ROW_NUMBER() OVER (
                               ORDER BY embedding <=> CAST(:qvec AS halfvec) ASC
                           ) AS vec_rank
                    FROM forge_pulse.ai_embeddings
                    WHERE source_type IN ('ORDINANCE', 'SYLLABUS')
                    ORDER BY embedding <=> CAST(:qvec AS halfvec) ASC
                    LIMIT 20
                ),
                fts_hits AS (
                    SELECT id, source_type, section_title, content_text, metadata,
                           CASE
                               WHEN :tsq <> '' THEN
                                   ts_rank_cd(content_tsv, to_tsquery('english', :tsq))
                               ELSE 0.0
                           END AS fts_score,
                           ROW_NUMBER() OVER (
                               ORDER BY
                                   CASE
                                       WHEN :tsq <> '' THEN
                                           ts_rank_cd(content_tsv, to_tsquery('english', :tsq))
                                       ELSE 0.0
                                   END DESC
                           ) AS fts_rank
                    FROM forge_pulse.ai_embeddings
                    WHERE source_type IN ('ORDINANCE', 'SYLLABUS')
                      AND :tsq <> ''
                      AND content_tsv @@ to_tsquery('english', :tsq)
                    ORDER BY fts_score DESC
                    LIMIT 20
                )
                SELECT COALESCE(v.id, f.id) AS id,
                       COALESCE(v.source_type, f.source_type) AS source_type,
                       COALESCE(v.section_title, f.section_title) AS section_title,
                       COALESCE(v.content_text, f.content_text) AS content_text,
                       COALESCE(v.metadata, f.metadata) AS metadata,
                       COALESCE(v.cosine_sim, 0.0) AS cosine_sim,
                       COALESCE(f.fts_score, 0.0) AS fts_score,
                       (
                           COALESCE(1.0 / (60 + v.vec_rank), 0.0)
                           + COALESCE(1.0 / (60 + f.fts_rank), 0.0)
                       ) AS rrf_score
                FROM vec_hits v
                FULL OUTER JOIN fts_hits f ON f.id = v.id
                ORDER BY rrf_score DESC, cosine_sim DESC
                LIMIT :top_k
                """
            ),
            {"qvec": qvec, "tsq": tsquery_expr, "top_k": top_k},
        )
    ).mappings().all()

    if not rows:
        return RagSearchOutcome(
            grounded=False,
            answer_md="Not found in campus handbook.",
            citations=[],
            model_used="rag-guard-refusal",
            input_tokens=0,
            output_tokens=0,
            latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
            fallback_mode=False,
        )

    best_cosine = max(float(r["cosine_sim"] or 0.0) for r in rows)
    best_fts = max(float(r["fts_score"] or 0.0) for r in rows)
    top_text = f"{rows[0]['section_title']} {rows[0]['content_text']}".lower()
    keyword_hits = sum(1 for kw in keywords if kw in top_text)
    keyword_ratio = (keyword_hits / len(keywords)) if keywords else 0.0

    if provider.is_vertex_backed:
        grounded_pass = best_cosine >= 0.72
    else:
        grounded_pass = best_cosine >= 0.72 or (
            best_fts >= 0.05 and keyword_hits >= 1 and keyword_ratio >= 0.34
        )

    if not grounded_pass:
        return RagSearchOutcome(
            grounded=False,
            answer_md="Not found in campus handbook.",
            citations=[],
            model_used="rag-guard-refusal",
            input_tokens=0,
            output_tokens=0,
            latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
            fallback_mode=False,
        )

    citations: list[RagCitation] = []
    context_chunks: list[dict[str, str]] = []
    for r in rows:
        meta = dict(r["metadata"] or {})
        ord_ref = _extract_ordinance_ref(str(r["section_title"]), meta, r["id"])
        citations.append(
            RagCitation(
                embedding_id=r["id"],
                source_type=str(r["source_type"]),
                section_title=str(r["section_title"]),
                ordinance_ref=ord_ref,
                similarity=round(float(r["cosine_sim"] or 0.0), 4),
                rrf_score=round(float(r["rrf_score"] or 0.0), 6),
                snippet=str(r["content_text"])[:240],
            )
        )
        context_chunks.append(
            {
                "ordinance_ref": ord_ref,
                "section_title": str(r["section_title"]),
                "content_text": str(r["content_text"]),
            }
        )

    try:
        gen = await breaker.execute(
            lambda: provider.synthesize_rag_answer(
                redacted_query=redacted_query,
                context_chunks=context_chunks,
            )
        )
    except AICircuitOpenError:
        return await pg_trgm_fallback_search(
            session=session,
            redacted_query=redacted_query,
            tsquery_expr=tsquery_expr,
            top_k=top_k,
            t0=t0,
        )

    answer = gen.value.strip()
    valid_refs = {c.ordinance_ref for c in citations}
    if answer != "Not found in campus handbook." and not any(
        f"[{ref}]" in answer or ref in answer for ref in valid_refs
    ):
        answer = f"{answer} [{citations[0].ordinance_ref}]"

    await guard.check_output(answer)

    return RagSearchOutcome(
        grounded=answer != "Not found in campus handbook.",
        answer_md=answer,
        citations=citations if answer != "Not found in campus handbook." else [],
        model_used=gen.model_used,
        input_tokens=gen.usage.input_tokens,
        output_tokens=gen.usage.output_tokens,
        latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
        fallback_mode=False,
    )


async def pg_trgm_fallback_search(
    *,
    session: AsyncSession,
    redacted_query: str,
    tsquery_expr: str,
    top_k: int,
    t0: float,
) -> RagSearchOutcome:
    """Deterministic <100ms PostgreSQL GIN FTS + pg_trgm fallback when circuit breaker is open."""
    rows: list[Any] = []
    if tsquery_expr:
        rows = list(
            (
                await session.execute(
                    text(
                        """
                        SELECT id, source_type, section_title, content_text, metadata,
                               similarity(section_title || ' ' || content_text, :qtext) AS trgm_sim,
                               ts_rank_cd(content_tsv, to_tsquery('english', :tsq)) AS fts_score
                        FROM forge_pulse.ai_embeddings
                        WHERE source_type IN ('ORDINANCE', 'SYLLABUS')
                          AND content_tsv @@ to_tsquery('english', :tsq)
                        ORDER BY fts_score DESC, trgm_sim DESC
                        LIMIT :top_k
                        """
                    ),
                    {"qtext": redacted_query, "tsq": tsquery_expr, "top_k": top_k},
                )
            ).mappings().all()
        )

    if not rows:
        rows = list(
            (
                await session.execute(
                    text(
                        """
                        SELECT id, source_type, section_title, content_text, metadata,
                               similarity(section_title || ' ' || content_text, :qtext) AS trgm_sim,
                               0.0 AS fts_score
                        FROM forge_pulse.ai_embeddings
                        WHERE source_type IN ('ORDINANCE', 'SYLLABUS')
                          AND similarity(section_title || ' ' || content_text, :qtext) > 0.15
                        ORDER BY trgm_sim DESC
                        LIMIT :top_k
                        """
                    ),
                    {"qtext": redacted_query, "top_k": top_k},
                )
            ).mappings().all()
        )

    if not rows:
        return RagSearchOutcome(
            grounded=False,
            answer_md=(
                "AI circuit breaker active — fallback found no matching campus handbook entry."
            ),
            citations=[],
            model_used="pg_trgm-fallback",
            input_tokens=0,
            output_tokens=0,
            latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
            fallback_mode=True,
        )

    citations = [
        RagCitation(
            embedding_id=r["id"],
            source_type=str(r["source_type"]),
            section_title=str(r["section_title"]),
            ordinance_ref=_extract_ordinance_ref(
                str(r["section_title"]), dict(r["metadata"] or {}), r["id"]
            ),
            similarity=round(float(r["trgm_sim"] or 0.0), 4),
            rrf_score=round(float(r["fts_score"] or 0.0), 6),
            snippet=str(r["content_text"])[:240],
        )
        for r in rows
    ]
    top = citations[0]
    return RagSearchOutcome(
        grounded=True,
        answer_md=(
            f"[DEGRADED FALLBACK // pg_trgm] [{top.ordinance_ref}] {rows[0]['content_text']}"
        ),
        citations=citations,
        model_used="pg_trgm-fallback",
        input_tokens=0,
        output_tokens=0,
        latency_ms=max(1, int((time.perf_counter() - t0) * 1000)),
        fallback_mode=True,
    )
