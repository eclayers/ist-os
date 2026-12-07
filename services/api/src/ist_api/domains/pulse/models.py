"""SQLAlchemy 2.0.59 async ORM models for IST Pulse & AI Embeddings in Schema 06: forge_pulse."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import HALFVEC
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from ist_api.db.base import Base


class Guild(Base):
    """Cross-campus engineering or creative Guild."""

    __tablename__ = "guilds"
    __table_args__ = {"schema": "forge_pulse"}

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    slug: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    forge_org_slug: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class PulsePost(Base):
    """Builder-typed Pulse feed post."""

    __tablename__ = "pulse_posts"
    __table_args__ = (
        CheckConstraint(
            "post_type IN ('SHIPPED', 'TEARDOWN_TIL', 'LOOKING_FOR_BUILDERS', 'CAMPUS_CULTURE')",
            name="post_type",
        ),
        Index("ix_pulse_posts_campus_created", "campus_id", "created_at"),
        {"schema": "forge_pulse"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    author_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("identity.users.id", ondelete="CASCADE"),
        nullable=False,
    )
    guild_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("forge_pulse.guilds.id")
    )
    post_type: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    body_md: Mapped[str] = mapped_column(Text, nullable=False)
    linked_repo_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("forge_pulse.repositories.id")
    )
    lfb_roles_needed: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'")
    )
    is_academic_safe: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    is_cross_campus: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    author_display_name: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("''")
    )
    author_campus_code: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("''")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class GuildMembership(Base):
    """Student/faculty membership in cross-campus engineering Guilds."""

    __tablename__ = "guild_memberships"
    __table_args__ = (
        CheckConstraint("role IN ('MEMBER', 'LEAD')", name="role"),
        UniqueConstraint("guild_id", "user_id"),
        Index("ix_guild_memberships_campus_user", "campus_id", "user_id"),
        {"schema": "forge_pulse"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    guild_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("forge_pulse.guilds.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("identity.users.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'MEMBER'"))
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class AiEmbedding(Base):
    """Hybrid pgvector 0.8.7 halfvec(1536) HNSW + STORED TSVECTOR RAG & matchmaking index."""

    __tablename__ = "ai_embeddings"
    __table_args__ = (
        CheckConstraint(
            "source_type IN ('ORDINANCE', 'SYLLABUS', 'POW_PROFILE', 'GUILD', 'PULSE_POST')",
            name="source_type",
        ),
        Index("ix_ai_embeddings_campus", "campus_id"),
        {"schema": "forge_pulse"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id")
    )
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    source_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    section_title: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("''")
    )
    content_text: Mapped[str] = mapped_column(Text, nullable=False)
    content_tsv: Mapped[Any] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('english', coalesce(section_title, '') || ' ' || content_text)",
            persisted=True,
        ),
    )
    embedding: Mapped[Any] = mapped_column(HALFVEC(1536), nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
