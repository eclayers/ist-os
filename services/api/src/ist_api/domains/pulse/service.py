"""IST Pulse domain service: DPDP Rule 10 minor-safe feeds, pgvector HNSW, Valkey fan-out."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ist_api.core.db import AsyncSessionFactory, rls_transaction
from ist_api.core.errors import AppProblemError
from ist_api.core.security import AuthPrincipal
from ist_api.core.valkey import ValkeyClient
from ist_api.domains.forge.models import Repository
from ist_api.domains.identity.models import Campus, User, WorkspaceLens
from ist_api.domains.pulse.embeddings import text_to_halfvec_literal
from ist_api.domains.pulse.models import Guild, GuildMembership, PulsePost
from ist_api.domains.pulse.schemas import (
    CreateGuildRequest,
    CreatePulsePostRequest,
    FeedRankingMode,
    GuildListResponse,
    GuildSummary,
    LinkedForgeTelemetry,
    MatchmakingCandidate,
    PulseFeedResponse,
    PulseMatchmakingResponse,
    PulsePostSummary,
)

_SLUG_RE = re.compile(r"[^a-z0-9-]+")


def _clean_slug(raw: str) -> str:
    return _SLUG_RE.sub("-", raw.lower()).strip("-")[:48] or "guild"


async def list_guilds(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
) -> GuildListResponse:
    """List cross-campus Guilds and caller membership status."""
    rows = (
        await session.execute(
            text(
                """
                SELECT
                    g.id, g.slug, g.name, g.description, g.forge_org_slug, g.created_at,
                    (SELECT count(*) FROM forge_pulse.guild_memberships m WHERE m.guild_id = g.id)
                        AS member_count,
                    EXISTS (
                        SELECT 1 FROM forge_pulse.guild_memberships m
                        WHERE m.guild_id = g.id AND m.user_id = :uid
                    ) AS is_member
                FROM forge_pulse.guilds g
                ORDER BY g.created_at DESC
                LIMIT 50
                """
            ),
            {"uid": principal.user_id},
        )
    ).mappings().all()

    return GuildListResponse(
        guilds=[
            GuildSummary(
                id=r["id"],
                slug=str(r["slug"]),
                name=str(r["name"]),
                description=str(r["description"]),
                forge_org_slug=str(r["forge_org_slug"]) if r["forge_org_slug"] else None,
                member_count=int(r["member_count"]),
                is_member=bool(r["is_member"]),
                created_at=r["created_at"],
            )
            for r in rows
        ]
    )


async def create_guild(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    req: CreateGuildRequest,
) -> GuildSummary:
    """Create a cross-campus Guild and auto-enroll creator as LEAD."""
    slug = _clean_slug(req.slug)
    guild = Guild(
        slug=slug,
        name=req.name.strip(),
        description=req.description.strip(),
        forge_org_slug=req.forge_org_slug,
        created_by=principal.user_id,
    )
    session.add(guild)
    await session.flush()

    membership = GuildMembership(
        campus_id=principal.campus_id,
        guild_id=guild.id,
        user_id=principal.user_id,
        role="LEAD",
    )
    session.add(membership)
    await session.flush()

    return GuildSummary(
        id=guild.id,
        slug=guild.slug,
        name=guild.name,
        description=guild.description,
        forge_org_slug=guild.forge_org_slug,
        member_count=1,
        is_member=True,
        created_at=guild.created_at,
    )


async def join_guild(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    guild_id: UUID,
) -> GuildSummary:
    """Join an existing cross-campus Guild idempotently."""
    guild = (
        await session.execute(select(Guild).where(Guild.id == guild_id))
    ).scalar_one_or_none()
    if guild is None:
        raise AppProblemError(
            status=404,
            code="GUILD_NOT_FOUND",
            title="Guild Not Found",
            detail="Requested Guild does not exist.",
        )

    await session.execute(
        text(
            """
            INSERT INTO forge_pulse.guild_memberships (campus_id, guild_id, user_id, role)
            VALUES (:cid, :gid, :uid, 'MEMBER')
            ON CONFLICT (guild_id, user_id) DO NOTHING
            """
        ),
        {"cid": principal.campus_id, "gid": guild_id, "uid": principal.user_id},
    )
    cnt = (
        await session.execute(
            text("SELECT count(*) FROM forge_pulse.guild_memberships WHERE guild_id = :gid"),
            {"gid": guild_id},
        )
    ).scalar_one()

    return GuildSummary(
        id=guild.id,
        slug=guild.slug,
        name=guild.name,
        description=guild.description,
        forge_org_slug=guild.forge_org_slug,
        member_count=int(cnt),
        is_member=True,
        created_at=guild.created_at,
    )


async def create_pulse_post(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    req: CreatePulsePostRequest,
    valkey: ValkeyClient,
) -> PulsePostSummary:
    """Publish a typed IST Pulse post, index adult vector, and fan out to Valkey feeds."""
    user = (
        await session.execute(select(User).where(User.id == principal.user_id))
    ).scalar_one()
    campus = (
        await session.execute(select(Campus).where(Campus.id == principal.campus_id))
    ).scalar_one()

    linked_repo: Repository | None = None
    if req.linked_repo_id is not None:
        linked_repo = (
            await session.execute(
                select(Repository).where(Repository.id == req.linked_repo_id)
            )
        ).scalar_one_or_none()
        if linked_repo is None:
            raise AppProblemError(
                status=404,
                code="FORGE_REPOSITORY_NOT_FOUND",
                title="Linked Repository Not Found",
                detail="linked_repo_id was not found in IST Forge.",
            )

    if req.post_type == "SHIPPED" and linked_repo is None and not req.live_demo_url:
        raise AppProblemError(
            status=400,
            code="SHIPPED_PROOF_REQUIRED",
            title="Proof-of-Work Link Required",
            detail="SHIPPED posts must attach a verified linked_repo_id or live_demo_url.",
        )

    body_text = req.body_md.strip()
    if req.live_demo_url and req.live_demo_url not in body_text:
        body_text = f"{body_text}\n\nDemo: {req.live_demo_url}"

    post = PulsePost(
        campus_id=principal.campus_id,
        author_id=principal.user_id,
        guild_id=req.guild_id,
        post_type=req.post_type,
        title=req.title.strip(),
        body_md=body_text,
        linked_repo_id=req.linked_repo_id,
        lfb_roles_needed=list(req.lfb_roles_needed),
        is_academic_safe=req.is_academic_safe,
        is_cross_campus=req.is_cross_campus,
        author_display_name=user.full_name,
        author_campus_code=campus.code,
    )
    session.add(post)
    await session.flush()

    # Only index behavioral matchmaking vectors for consenting adult accounts
    if not user.is_minor and user.behavioral_profiling_enabled:
        embed_text = " ".join(
            [
                post.post_type,
                post.title,
                post.body_md,
                " ".join(post.lfb_roles_needed),
                campus.code,
            ]
        )
        vec_literal = text_to_halfvec_literal(embed_text)
        await session.execute(
            text(
                """
                INSERT INTO forge_pulse.ai_embeddings (
                    campus_id, source_type, source_id, section_title,
                    content_text, embedding, metadata
                )
                VALUES (
                    :cid, 'PULSE_POST', :sid, :title, :body,
                    CAST(:vec AS halfvec), CAST(:meta AS jsonb)
                )
                """
            ),
            {
                "cid": principal.campus_id,
                "sid": post.id,
                "title": post.title,
                "body": f"{post.post_type}: {post.body_md[:500]}",
                "vec": vec_literal,
                "meta": json.dumps(
                    {
                        "is_cross_campus": post.is_cross_campus,
                        "is_academic_safe": post.is_academic_safe,
                        "post_type": post.post_type,
                        "campus_code": campus.code,
                    }
                ),
            },
        )

    # Valkey 9.2 fan-out: cache up to 200 post IDs per author/guild member (24h TTL)
    score_ms = float(datetime.now(UTC).timestamp() * 1000.0)
    await valkey.push_pulse_feed_item(str(principal.user_id), str(post.id), score_ms)
    if req.guild_id is not None:
        member_ids = (
            await session.execute(
                text(
                    """
                    SELECT user_id FROM forge_pulse.guild_memberships
                    WHERE guild_id = :gid LIMIT 200
                    """
                ),
                {"gid": req.guild_id},
            )
        ).scalars().all()
        for uid in member_ids:
            if uid != principal.user_id:
                await valkey.push_pulse_feed_item(str(uid), str(post.id), score_ms)

    await valkey.publish_pulse_event(
        str(principal.campus_id),
        json.dumps(
            {
                "type": "PULSE_POST_CREATED",
                "post_id": str(post.id),
                "post_type": post.post_type,
                "title": post.title,
                "is_academic_safe": post.is_academic_safe,
                "campus_code": campus.code,
            }
        ),
    )

    telemetry = (
        LinkedForgeTelemetry(
            repository_id=linked_repo.id,
            repo_full_name=linked_repo.repo_full_name,
            latest_ci_status=linked_repo.latest_ci_status,
            ci_score_pct=linked_repo.ci_score_pct,
            latest_commit_sha=linked_repo.latest_commit_sha,
            updated_at=linked_repo.updated_at,
        )
        if linked_repo is not None
        else None
    )

    return PulsePostSummary(
        id=post.id,
        campus_id=post.campus_id,
        author_id=post.author_id,
        author_display_name=post.author_display_name,
        author_campus_code=post.author_campus_code,
        guild_id=post.guild_id,
        post_type=post.post_type,  # type: ignore[arg-type]
        title=post.title,
        body_md=post.body_md,
        linked_repo_id=post.linked_repo_id,
        forge_telemetry=telemetry,
        lfb_roles_needed=list(post.lfb_roles_needed or []),
        is_academic_safe=post.is_academic_safe,
        is_cross_campus=post.is_cross_campus,
        created_at=post.created_at,
    )


async def get_pulse_feed(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    valkey: ValkeyClient,
    campus_filter: str | None = None,
    guild_id: UUID | None = None,
    post_type: str | None = None,
    lens_override: WorkspaceLens | None = None,
    mode: str = "chronological",
    limit: int = 30,
) -> PulseFeedResponse:
    """Fetch Pulse feed enforcing DPDP minor chronological lock & EXAM_FOCUS academic mute."""
    user = (
        await session.execute(select(User).where(User.id == principal.user_id))
    ).scalar_one()
    effective_lens = lens_override or user.active_lens
    exam_muted = effective_lens == WorkspaceLens.EXAM_FOCUS

    # DPDP Rule 10 Hard Lock: Minors or non-profiled users NEVER get behavioral ranking
    profiling_allowed = (not user.is_minor) and bool(user.behavioral_profiling_enabled)
    ranking_mode: FeedRankingMode = "CHRONOLOGICAL_ONLY"

    vector_ordered_ids: list[UUID] = []
    if profiling_allowed and not exam_muted and mode == "matchmaking":
        ranking_mode = "VECTOR_ITERATIVE"
        await session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
        qvec = text_to_halfvec_literal("systems builder python typescript react hackathon")
        vec_rows = (
            await session.execute(
                text(
                    """
                    SELECT source_id
                    FROM forge_pulse.ai_embeddings
                    WHERE source_type = 'PULSE_POST'
                    ORDER BY embedding <=> CAST(:qvec AS halfvec)
                    LIMIT :lim
                    """
                ),
                {"qvec": qvec, "lim": limit},
            )
        ).scalars().all()
        vector_ordered_ids = [UUID(str(sid)) for sid in vec_rows]

    stmt = select(PulsePost)
    if exam_muted:
        stmt = stmt.where(PulsePost.is_academic_safe.is_(True))
    if campus_filter and campus_filter != "ALL":
        stmt = stmt.where(PulsePost.author_campus_code == campus_filter)
    if guild_id is not None:
        stmt = stmt.where(PulsePost.guild_id == guild_id)
    if post_type:
        stmt = stmt.where(PulsePost.post_type == post_type)

    stmt = stmt.order_by(PulsePost.created_at.desc(), PulsePost.id.desc()).limit(limit)
    posts = list((await session.execute(stmt)).scalars().all())

    if ranking_mode == "VECTOR_ITERATIVE" and vector_ordered_ids:
        rank_map = {pid: idx for idx, pid in enumerate(vector_ordered_ids)}
        posts.sort(key=lambda p: (rank_map.get(p.id, 999999), -p.created_at.timestamp()))

    repo_ids = {p.linked_repo_id for p in posts if p.linked_repo_id is not None}
    repo_map: dict[UUID, Repository] = {}
    if repo_ids:
        repos = (
            await session.execute(select(Repository).where(Repository.id.in_(repo_ids)))
        ).scalars().all()
        repo_map = {r.id: r for r in repos}

    cached_ids = await valkey.get_pulse_feed_ids(str(principal.user_id), limit=200)

    summaries: list[PulsePostSummary] = []
    for p in posts:
        linked = repo_map.get(p.linked_repo_id) if p.linked_repo_id else None
        telemetry = (
            LinkedForgeTelemetry(
                repository_id=linked.id,
                repo_full_name=linked.repo_full_name,
                latest_ci_status=linked.latest_ci_status,
                ci_score_pct=linked.ci_score_pct,
                latest_commit_sha=linked.latest_commit_sha,
                updated_at=linked.updated_at,
            )
            if linked is not None
            else None
        )
        summaries.append(
            PulsePostSummary(
                id=p.id,
                campus_id=p.campus_id,
                author_id=p.author_id,
                author_display_name=p.author_display_name,
                author_campus_code=p.author_campus_code,
                guild_id=p.guild_id,
                post_type=p.post_type,  # type: ignore[arg-type]
                title=p.title,
                body_md=p.body_md,
                linked_repo_id=p.linked_repo_id,
                forge_telemetry=telemetry,
                lfb_roles_needed=list(p.lfb_roles_needed or []),
                is_academic_safe=p.is_academic_safe,
                is_cross_campus=p.is_cross_campus,
                created_at=p.created_at,
            )
        )

    return PulseFeedResponse(
        posts=summaries,
        ranking_mode=ranking_mode,
        exam_focus_muted=exam_muted,
        behavioral_profiling_active=profiling_allowed,
        cached_post_ids_count=len(cached_ids),
    )


async def get_cross_campus_matchmaking(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    skills_query: str = "distributed systems rust python react",
    limit: int = 10,
) -> PulseMatchmakingResponse:
    """Execute pgvector 0.8.7 iterative HNSW scan for consenting adults; disabled for minors."""
    user = (
        await session.execute(select(User).where(User.id == principal.user_id))
    ).scalar_one()
    profiling_allowed = (not user.is_minor) and bool(user.behavioral_profiling_enabled)
    if not profiling_allowed:
        return PulseMatchmakingResponse(
            ranking_mode="CHRONOLOGICAL_ONLY",
            behavioral_profiling_active=False,
            candidates=[],
        )

    qvec = text_to_halfvec_literal(skills_query)
    async with rls_transaction(
        campus_id=principal.campus_id,
        user_id=principal.user_id,
        cross_campus=True,
        session_factory=AsyncSessionFactory,
    ) as xc_session:
        await xc_session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
        rows = (
            await xc_session.execute(
                text(
                    """
                    SELECT
                        source_type,
                        source_id,
                        section_title,
                        content_text,
                        1.0 - (embedding <=> CAST(:qvec AS halfvec)) AS similarity_score
                    FROM forge_pulse.ai_embeddings
                    WHERE source_type IN ('PULSE_POST', 'GUILD', 'POW_PROFILE')
                      AND (
                          campus_id = :cid
                          OR COALESCE((metadata->>'is_cross_campus')::boolean, false) = true
                      )
                    ORDER BY embedding <=> CAST(:qvec AS halfvec)
                    LIMIT :lim
                    """
                ),
                {"qvec": qvec, "cid": principal.campus_id, "lim": limit},
            )
        ).mappings().all()

    return PulseMatchmakingResponse(
        ranking_mode="VECTOR_ITERATIVE",
        behavioral_profiling_active=True,
        candidates=[
            MatchmakingCandidate(
                source_type=str(r["source_type"]),
                source_id=r["source_id"],
                section_title=str(r["section_title"]),
                content_text=str(r["content_text"]),
                similarity_score=round(float(r["similarity_score"]), 4),
            )
            for r in rows
        ],
    )
