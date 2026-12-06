"""SQLAlchemy 2.0.59 async ORM models for IST Forge tables inside Schema 06: forge_pulse."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from ist_api.db.base import Base


class Repository(Base):
    """Headless Forgejo repository metadata and CI telemetry."""

    __tablename__ = "repositories"
    __table_args__ = (
        CheckConstraint(
            "visibility IN ('PRIVATE', 'CAMPUS', 'CROSS_CAMPUS', 'PUBLIC_MIRROR')",
            name="visibility",
        ),
        CheckConstraint(
            "latest_ci_status IN ('PENDING', 'PASSED', 'FAILED')",
            name="latest_ci_status",
        ),
        Index("ix_forge_repositories_campus_owner", "campus_id", "owner_user_id"),
        {"schema": "forge_pulse"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    forgejo_repo_id: Mapped[int] = mapped_column(BigInteger, unique=True, nullable=False)
    owner_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.users.id")
    )
    course_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("academics.courses.id")
    )
    repo_full_name: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    visibility: Mapped[str] = mapped_column(Text, nullable=False)
    github_mirror_url: Mapped[str | None] = mapped_column(Text)
    latest_ci_status: Mapped[str | None] = mapped_column(Text)
    ci_score_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class PowArtifact(Base):
    """Verified Proof-of-Work artifact feeding the student engineering graph."""

    __tablename__ = "pow_artifacts"
    __table_args__ = (
        CheckConstraint(
            "artifact_type IN ("
            "'FORGE_COMMIT_BATCH', 'CI_ASSIGNMENT_PASS', 'HACKATHON_AWARD', "
            "'CERTIFICATION', 'SHIPPED_PROJECT'"
            ")",
            name="artifact_type",
        ),
        Index("ix_forge_pow_artifacts_campus_user", "campus_id", "user_id"),
        {"schema": "forge_pulse"},
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("uuidv7()")
    )
    campus_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("identity.campuses.id"), nullable=False
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("identity.users.id", ondelete="CASCADE"),
        nullable=False,
    )
    artifact_type: Mapped[str] = mapped_column(Text, nullable=False)
    source_ref_id: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    skills_extracted: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'")
    )
    recruiter_visible: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    verified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
