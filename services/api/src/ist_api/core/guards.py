"""Layered runtime authorization, JIT GiST, DPDP consent, and bound-device guards."""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import Depends
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ist_api.core.db import get_rls_session
from ist_api.core.errors import AppProblemError
from ist_api.core.security import (
    AuthPrincipal,
    get_current_principal,
    verify_ecdsa_device_signature,
)
from ist_api.domains.identity.models import BoundDevice, RoleTier, User

PrincipalDep = Callable[..., Coroutine[Any, Any, AuthPrincipal]]
DPDPScope = Literal["PULSE_SOCIAL", "LIVE_ROOMS", "ALL_NON_ACADEMIC"]


def require_roles(
    *allowed_tiers: RoleTier,
    allow_cross_campus: bool = False,
) -> PrincipalDep:
    """Validate base institutional role_tier and cross-campus boundary."""

    async def _guard(
        principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    ) -> AuthPrincipal:
        if principal.role not in allowed_tiers:
            raise AppProblemError(
                status=403,
                code="INSUFFICIENT_ROLE",
                title="Role Authorization Failed",
                detail="Your institutional role does not permit this operation.",
            )
        if (
            principal.cross_campus_allowed
            and not allow_cross_campus
            and principal.role != RoleTier.EXEC_MANAGEMENT
        ):
            raise AppProblemError(
                status=403,
                code="CROSS_CAMPUS_FORBIDDEN",
                title="Cross-Campus Access Denied",
                detail="Cross-campus queries are restricted to executive or scoped routes.",
            )
        return principal

    return _guard


def require_jit_perm(scope_prefix: str, permission: str) -> PrincipalDep:
    """Verify indexed GiST active JIT elevation window (valid_window @> now())."""

    async def _guard(
        principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
        session: Annotated[AsyncSession, Depends(get_rls_session)],
    ) -> AuthPrincipal:
        row = (
            await session.execute(
                text(
                    """
                    SELECT id
                    FROM identity.jit_role_grants
                    WHERE user_id = :uid
                      AND scope_prefix = :scope_prefix
                      AND valid_window @> now()
                      AND NOT revoked_early
                      AND :perm = ANY(permissions)
                    LIMIT 1
                    """
                ),
                {
                    "uid": principal.user_id,
                    "scope_prefix": scope_prefix,
                    "perm": permission,
                },
            )
        ).first()
        if row is None:
            raise AppProblemError(
                status=403,
                code="JIT_PERMISSION_DENIED",
                title="JIT Permission Required",
                detail="No active JIT privilege window covers this action.",
            )
        return principal

    return _guard


def require_dpdp_consent(scope: DPDPScope) -> PrincipalDep:
    """Gate non-academic routes for minor/guardian accounts per India DPDP Rules 10-11."""

    async def _guard(
        principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
        session: Annotated[AsyncSession, Depends(get_rls_session)],
    ) -> AuthPrincipal:
        user_row = (
            await session.execute(
                select(User.is_minor, User.has_lawful_guardian).where(User.id == principal.user_id)
            )
        ).first()
        if user_row is None:
            raise AppProblemError(
                status=401,
                code="UNAUTHORIZED",
                title="Unknown User",
                detail="Authenticated user record not found in campus tenant.",
            )
        is_minor_db, has_guardian_db = bool(user_row[0]), bool(user_row[1])
        if not (principal.is_minor or is_minor_db or has_guardian_db):
            return principal

        consent_row = (
            await session.execute(
                text(
                    """
                    SELECT id
                    FROM identity.parental_consents
                    WHERE student_user_id = :uid
                      AND revoked_at IS NULL
                      AND consent_scope IN (:scope, 'ALL_NON_ACADEMIC')
                    LIMIT 1
                    """
                ),
                {"uid": principal.user_id, "scope": scope},
            )
        ).first()
        if consent_row is None:
            raise AppProblemError(
                status=403,
                code="DPDP_PARENTAL_CONSENT_REQUIRED",
                title="Verifiable Parental Consent Required",
                detail=(
                    "India DPDP Rules 10-11 require active verifiable parental consent "
                    f"for scope '{scope}'."
                ),
                meta={"scope": scope},
            )
        return principal

    return _guard


async def fetch_active_bound_device(session: AsyncSession, *, user_id: UUID) -> BoundDevice:
    """Fetch active primary bound device for user without enforcing cooldown yet."""
    device = (
        await session.execute(
            select(BoundDevice).where(
                BoundDevice.user_id == user_id,
                BoundDevice.is_primary.is_(True),
                BoundDevice.revoked_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if device is None:
        raise AppProblemError(
            status=403,
            code="DEVICE_NOT_BOUND",
            title="Primary Device Not Bound",
            detail="A hardware-bound primary device is required for this operation.",
        )
    return device


def assert_device_not_in_cooldown(device: BoundDevice) -> None:
    """Reject attendance checks if the newly swapped device is within 24h cooldown."""
    now = datetime.now(UTC)
    if device.cooldown_until is not None and device.cooldown_until > now:
        raise AppProblemError(
            status=403,
            code="DEVICE_COOLDOWN_ACTIVE",
            title="Device Swap Cooldown Active",
            detail="Attendance check-in is locked for 24h after primary device swap.",
            meta={"cooldown_until": device.cooldown_until.isoformat()},
        )


def assert_device_signature(
    device: BoundDevice,
    *,
    public_key_pem: str,
    payload: bytes,
    signature_b64: str,
) -> None:
    """Verify ECDSA hardware signature against bound_devices.hardware_pubkey_hash."""
    if not verify_ecdsa_device_signature(
        public_key_pem=public_key_pem,
        expected_pubkey_hash=device.hardware_pubkey_hash,
        payload=payload,
        signature_b64=signature_b64,
    ):
        raise AppProblemError(
            status=403,
            code="DEVICE_SIGNATURE_INVALID",
            title="Hardware Device Attestation Failed",
            detail="Device ECDSA signature does not match bound hardware public key.",
        )
