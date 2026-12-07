"""Identity domain service: OIDC bootstrap, WebAuthn 3.0.1, refresh rotation, device bind, DPDP."""

from __future__ import annotations

import base64
import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import jwt
import webauthn
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from ist_api.core.config import settings
from ist_api.core.db import AsyncSessionFactory, rls_transaction
from ist_api.core.errors import AppProblemError
from ist_api.core.rsabssa import blind_sign, serialize_public_key_pem
from ist_api.core.security import (
    AuthPrincipal,
    generate_opaque_refresh_token,
    get_anon_rsa_keys,
    hash_sha256_text,
    issue_access_token,
)
from ist_api.core.valkey import ValkeyClient
from ist_api.domains.audit.models import AuditEvent
from ist_api.domains.identity.models import (
    BoundDevice,
    Campus,
    ParentalConsent,
    Passkey,
    User,
)
from ist_api.domains.identity.schemas import (
    AnonTokenIssueRequest,
    AnonTokenIssueResponse,
    DeviceBindRequest,
    DeviceBindResponse,
    DPDPConsentRequest,
    DPDPConsentResponse,
    OIDCBootstrapRequest,
    OIDCBootstrapResponse,
    PasskeyLoginOptionsRequest,
    PasskeyOptionsResponse,
    PasskeyRegisterOptionsRequest,
    PasskeyRegisterVerifyRequest,
    PasskeyRegisterVerifyResponse,
    PasskeyVerifyRequest,
    TokenPairResponse,
    UpdatePreferencesRequest,
    UpdatePreferencesResponse,
    UserProfileResponse,
)


async def _append_audit_event(
    session: AsyncSession,
    *,
    campus_id: UUID,
    actor_user_id: UUID | None,
    action_code: str,
    target_table: str,
    target_id: UUID,
    before_state: dict[str, Any] | None = None,
    after_state: dict[str, Any] | None = None,
) -> None:
    session.add(
        AuditEvent(
            campus_id=campus_id,
            actor_user_id=actor_user_id,
            action_code=action_code,
            target_table=target_table,
            target_id=target_id,
            before_state=before_state,
            after_state=after_state,
        )
    )


async def oidc_bootstrap(req: OIDCBootstrapRequest) -> OIDCBootstrapResponse:
    """Verify institutional OIDC token (fail-closed in production) and active campus enrollment."""
    verified_email: str | None = None

    if settings.environment == "production":
        if not (settings.oidc_jwks_url and settings.oidc_issuer and settings.oidc_client_id):
            raise AppProblemError(
                status=503,
                code="OIDC_NOT_CONFIGURED",
                title="OIDC Provider Not Configured",
                detail="Production OIDC JWKS verification is not configured.",
            )
        if not req.id_token:
            raise AppProblemError(
                status=401,
                code="OIDC_TOKEN_REQUIRED",
                title="OIDC Token Required",
                detail="An institutional OIDC id_token is required in production.",
            )

    if req.id_token:
        if not (settings.oidc_jwks_url and settings.oidc_issuer and settings.oidc_client_id):
            raise AppProblemError(
                status=401,
                code="OIDC_VERIFICATION_FAILED",
                title="OIDC Verification Failed",
                detail="OIDC JWKS verification endpoints are not configured.",
            )
        try:
            jwk_client = jwt.PyJWKClient(settings.oidc_jwks_url)
            signing_key = jwk_client.get_signing_key_from_jwt(req.id_token)
            claims = jwt.decode(
                req.id_token,
                signing_key.key,
                algorithms=["RS256", "ES256", "EdDSA"],
                audience=settings.oidc_client_id,
                issuer=settings.oidc_issuer,
                options={"require": ["exp", "sub", "email"]},
            )
            hd = str(claims.get("hd", ""))
            if settings.oidc_allowed_hd and hd != settings.oidc_allowed_hd:
                raise ValueError("Invalid institutional hd domain.")
            verified_email = str(claims["email"]).lower()
        except Exception as exc:
            raise AppProblemError(
                status=401,
                code="OIDC_VERIFICATION_FAILED",
                title="OIDC Verification Failed",
                detail="Institutional OIDC token validation failed.",
            ) from exc
    else:
        if settings.environment == "production" or not req.dev_email:
            raise AppProblemError(
                status=401,
                code="OIDC_TOKEN_REQUIRED",
                title="OIDC Token Required",
                detail="Institutional email or OIDC token is required.",
            )
        email_candidate = req.dev_email.strip().lower()
        if not email_candidate.endswith(f"@{settings.oidc_allowed_hd}"):
            raise AppProblemError(
                status=403,
                code="OIDC_DOMAIN_FORBIDDEN",
                title="Institutional Domain Required",
                detail=f"Email must belong to @{settings.oidc_allowed_hd}.",
            )
        verified_email = email_candidate

    async with rls_transaction(campus_id=req.campus_id, session_factory=AsyncSessionFactory) as s:
        user = (
            await s.execute(
                select(User).where(
                    User.campus_id == req.campus_id,
                    func.lower(User.email) == verified_email,
                    User.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if user is None:
            raise AppProblemError(
                status=404,
                code="ENROLLMENT_NOT_FOUND",
                title="Institutional Enrollment Not Found",
                detail="No active campus account matches the verified institutional email.",
            )
        passkey_count = (
            await s.execute(select(func.count(Passkey.id)).where(Passkey.user_id == user.id))
        ).scalar_one()
        return OIDCBootstrapResponse(
            user_id=user.id,
            campus_id=user.campus_id,
            email=user.email,
            full_name=user.full_name,
            role=user.base_role,
            is_minor=user.is_minor,
            has_passkey=int(passkey_count) > 0,
        )


async def generate_passkey_register_options(
    req: PasskeyRegisterOptionsRequest,
    valkey: ValkeyClient,
) -> PasskeyOptionsResponse:
    """Generate WebAuthn 3.0.1 registration options and store challenge in Valkey."""
    async with rls_transaction(
        campus_id=req.campus_id,
        user_id=req.user_id,
        session_factory=AsyncSessionFactory,
    ) as s:
        user = (
            await s.execute(
                select(User).where(User.id == req.user_id, User.is_active.is_(True))
            )
        ).scalar_one_or_none()
        if user is None:
            raise AppProblemError(
                status=404,
                code="USER_NOT_FOUND",
                title="User Not Found",
                detail="Active user not found for passkey registration.",
            )
        existing_creds = (
            await s.execute(select(Passkey.credential_id).where(Passkey.user_id == user.id))
        ).scalars().all()

        options = webauthn.generate_registration_options(
            rp_id=settings.webauthn_rp_id,
            rp_name=settings.webauthn_rp_name,
            user_id=user.id.bytes,
            user_name=user.email,
            user_display_name=user.full_name,
            exclude_credentials=[
                PublicKeyCredentialDescriptor(id=bytes(cid)) for cid in existing_creds
            ],
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.PREFERRED,
                user_verification=UserVerificationRequirement.PREFERRED,
            ),
        )

    challenge_id = uuid4().hex
    challenge_b64 = bytes_to_base64url(options.challenge)
    await valkey.store_webauthn_challenge(
        challenge_id,
        json.dumps(
            {
                "challenge_b64": challenge_b64,
                "user_id": str(user.id),
                "campus_id": str(user.campus_id),
                "purpose": "register",
            }
        ),
        ttl_seconds=300,
    )
    options_dict = json.loads(webauthn.options_to_json(options))
    return PasskeyOptionsResponse(challenge_id=challenge_id, options=options_dict)


async def verify_passkey_register(
    req: PasskeyRegisterVerifyRequest,
    valkey: ValkeyClient,
) -> PasskeyRegisterVerifyResponse:
    """Consume Valkey challenge via DELIFEQ, verify WebAuthn 3.0.1 attestation, persist passkey."""
    raw_challenge = await valkey.consume_webauthn_challenge(req.challenge_id)
    if raw_challenge is None:
        raise AppProblemError(
            status=401,
            code="WEBAUTHN_CHALLENGE_EXPIRED",
            title="Challenge Expired or Replayed",
            detail="WebAuthn registration challenge was missing, expired, or already used.",
        )

    meta = json.loads(raw_challenge)
    if meta.get("purpose") != "register":
        raise AppProblemError(
            status=401,
            code="WEBAUTHN_PURPOSE_MISMATCH",
            title="Challenge Purpose Mismatch",
            detail="Challenge cannot be used for passkey registration.",
        )

    campus_id = UUID(meta["campus_id"])
    user_id = UUID(meta["user_id"])
    expected_challenge = base64url_to_bytes(meta["challenge_b64"])

    try:
        verified = webauthn.verify_registration_response(
            credential=req.credential,
            expected_challenge=expected_challenge,
            expected_rp_id=settings.webauthn_rp_id,
            expected_origin=settings.webauthn_origin,
            require_user_presence=True,
            require_user_verification=False,
        )
    except WebAuthnException as exc:
        raise AppProblemError(
            status=401,
            code="WEBAUTHN_REGISTRATION_FAILED",
            title="Passkey Registration Failed",
            detail="WebAuthn attestation verification failed.",
        ) from exc

    aaguid_val: UUID | None = None
    if verified.aaguid:
        try:
            aaguid_val = UUID(str(verified.aaguid))
        except ValueError:
            aaguid_val = None

    async with rls_transaction(
        campus_id=campus_id,
        user_id=user_id,
        session_factory=AsyncSessionFactory,
    ) as s:
        passkey = Passkey(
            campus_id=campus_id,
            user_id=user_id,
            credential_id=verified.credential_id,
            public_key=verified.credential_public_key,
            sign_count=verified.sign_count,
            aaguid=aaguid_val,
            transports=[],
            device_label=req.device_label,
        )
        s.add(passkey)
        await s.flush()
        await _append_audit_event(
            s,
            campus_id=campus_id,
            actor_user_id=user_id,
            action_code="PASSKEY_REGISTERED",
            target_table="identity.passkeys",
            target_id=passkey.id,
            after_state={"sign_count": verified.sign_count},
        )
        return PasskeyRegisterVerifyResponse(
            passkey_id=passkey.id,
            credential_id_b64=bytes_to_base64url(verified.credential_id),
            sign_count=verified.sign_count,
        )


async def generate_passkey_login_options(
    req: PasskeyLoginOptionsRequest,
    valkey: ValkeyClient,
    *,
    purpose: str = "login",
) -> PasskeyOptionsResponse:
    """Generate WebAuthn 3.0.1 authentication options and store Valkey challenge."""
    if not req.email and not req.user_id:
        raise AppProblemError(
            status=400,
            code="IDENTIFIER_REQUIRED",
            title="User Identifier Required",
            detail="Provide email or user_id to generate authentication options.",
        )

    async with rls_transaction(campus_id=req.campus_id, session_factory=AsyncSessionFactory) as s:
        stmt = select(User).where(User.campus_id == req.campus_id, User.is_active.is_(True))
        if req.user_id is not None:
            stmt = stmt.where(User.id == req.user_id)
        elif req.email is not None:
            stmt = stmt.where(func.lower(User.email) == req.email.strip().lower())
        user = (await s.execute(stmt)).scalar_one_or_none()
        if user is None:
            raise AppProblemError(
                status=404,
                code="USER_NOT_FOUND",
                title="User Not Found",
                detail="No active account found for login options.",
            )
        passkeys = (
            await s.execute(select(Passkey).where(Passkey.user_id == user.id))
        ).scalars().all()
        if not passkeys:
            raise AppProblemError(
                status=404,
                code="PASSKEY_NOT_FOUND",
                title="No Registered Passkeys",
                detail="User has no registered FIDO2 passkeys.",
            )

        options = webauthn.generate_authentication_options(
            rp_id=settings.webauthn_rp_id,
            allow_credentials=[
                PublicKeyCredentialDescriptor(id=bytes(pk.credential_id)) for pk in passkeys
            ],
            user_verification=UserVerificationRequirement.PREFERRED,
        )

    challenge_id = uuid4().hex
    await valkey.store_webauthn_challenge(
        challenge_id,
        json.dumps(
            {
                "challenge_b64": bytes_to_base64url(options.challenge),
                "user_id": str(user.id),
                "campus_id": str(user.campus_id),
                "purpose": purpose,
            }
        ),
        ttl_seconds=300,
    )
    return PasskeyOptionsResponse(
        challenge_id=challenge_id,
        options=json.loads(webauthn.options_to_json(options)),
    )


async def _verify_passkey_assertion(
    *,
    challenge_id: str,
    credential: dict[str, Any],
    expected_purposes: set[str],
    valkey: ValkeyClient,
    expected_user_id: UUID | None = None,
) -> tuple[User, Passkey]:
    """Consume Valkey challenge atomically via DELIFEQ and verify WebAuthn assertion."""
    raw_challenge = await valkey.consume_webauthn_challenge(challenge_id)
    if raw_challenge is None:
        raise AppProblemError(
            status=401,
            code="WEBAUTHN_CHALLENGE_EXPIRED",
            title="Challenge Expired or Replayed",
            detail="WebAuthn challenge was missing, expired, or already consumed.",
        )

    meta = json.loads(raw_challenge)
    if meta.get("purpose") not in expected_purposes:
        raise AppProblemError(
            status=401,
            code="WEBAUTHN_PURPOSE_MISMATCH",
            title="Challenge Purpose Mismatch",
            detail="Challenge purpose does not match requested operation.",
        )

    campus_id = UUID(meta["campus_id"])
    user_id = UUID(meta["user_id"])
    if expected_user_id is not None and user_id != expected_user_id:
        raise AppProblemError(
            status=403,
            code="WEBAUTHN_USER_MISMATCH",
            title="User Mismatch",
            detail="Step-up passkey assertion belongs to a different user.",
        )

    raw_id_str = str(credential.get("rawId") or credential.get("id") or "")
    if not raw_id_str:
        raise AppProblemError(
            status=401,
            code="WEBAUTHN_INVALID_CREDENTIAL",
            title="Invalid Passkey Credential",
            detail="Missing credential identifier in WebAuthn assertion.",
        )
    cred_id_bytes = base64url_to_bytes(raw_id_str)
    expected_challenge = base64url_to_bytes(meta["challenge_b64"])

    async with rls_transaction(
        campus_id=campus_id,
        user_id=user_id,
        session_factory=AsyncSessionFactory,
    ) as s:
        user = (
            await s.execute(select(User).where(User.id == user_id, User.is_active.is_(True)))
        ).scalar_one_or_none()
        passkey = (
            await s.execute(
                select(Passkey).where(
                    Passkey.user_id == user_id,
                    Passkey.credential_id == cred_id_bytes,
                )
            )
        ).scalar_one_or_none()
        if user is None or passkey is None:
            raise AppProblemError(
                status=401,
                code="PASSKEY_NOT_FOUND",
                title="Unknown Passkey",
                detail="Passkey credential not recognized for active user.",
            )

        try:
            verified = webauthn.verify_authentication_response(
                credential=credential,
                expected_challenge=expected_challenge,
                expected_rp_id=settings.webauthn_rp_id,
                expected_origin=settings.webauthn_origin,
                credential_public_key=bytes(passkey.public_key),
                credential_current_sign_count=int(passkey.sign_count),
                require_user_verification=False,
            )
        except WebAuthnException as exc:
            raise AppProblemError(
                status=401,
                code="WEBAUTHN_ASSERTION_FAILED",
                title="Passkey Verification Failed",
                detail="WebAuthn signature or counter verification failed.",
            ) from exc

        stored_count = int(passkey.sign_count)
        new_count = int(verified.new_sign_count)
        if (stored_count > 0 or new_count > 0) and new_count <= stored_count:
            await _append_audit_event(
                s,
                campus_id=campus_id,
                actor_user_id=user_id,
                action_code="PASSKEY_CLONE_SUSPECTED",
                target_table="identity.passkeys",
                target_id=passkey.id,
                before_state={"sign_count": stored_count},
                after_state={"sign_count": new_count},
            )
            raise AppProblemError(
                status=401,
                code="PASSKEY_CLONED",
                title="Passkey Counter Anomaly",
                detail="Authenticator sign_count did not increment monotonically.",
            )

        passkey.sign_count = new_count
        passkey.last_used_at = datetime.now(UTC)
        await s.flush()
        s.expunge(user)
        s.expunge(passkey)
        return user, passkey


async def verify_passkey_login(
    req: PasskeyVerifyRequest,
    valkey: ValkeyClient,
) -> TokenPairResponse:
    """Verify WebAuthn assertion, mint Ed25519 JWT, and store HEXPIRE refresh token."""
    user, _passkey = await _verify_passkey_assertion(
        challenge_id=req.challenge_id,
        credential=req.credential,
        expected_purposes={"login"},
        valkey=valkey,
    )
    access_token, ttl = issue_access_token(
        user_id=user.id,
        campus_id=user.campus_id,
        role=user.base_role,
        is_minor=user.is_minor,
    )
    refresh_raw, refresh_sha256 = generate_opaque_refresh_token()
    await valkey.set_refresh_token_field(
        str(user.id),
        req.device_id,
        refresh_sha256,
        ttl_seconds=settings.refresh_token_ttl_sec,
        campus_id=str(user.campus_id),
    )
    return TokenPairResponse(
        access_token=access_token,
        expires_in=ttl,
        refresh_token=refresh_raw,
        device_id=req.device_id,
        user_id=user.id,
        campus_id=user.campus_id,
        role=user.base_role,
        is_minor=user.is_minor,
    )


async def rotate_refresh_token(
    raw_refresh_token: str,
    valkey: ValkeyClient,
) -> TokenPairResponse:
    """Rotate refresh token with Valkey HEXPIRE; trigger reuse-detection panic on replay."""
    token_sha256 = hash_sha256_text(raw_refresh_token)
    meta = await valkey.get_refresh_meta(token_sha256)
    if meta is None:
        raise AppProblemError(
            status=401,
            code="REFRESH_TOKEN_INVALID",
            title="Invalid Refresh Token",
            detail="Refresh token is invalid or expired.",
        )

    parts = meta.split(":", 3)
    if len(parts) != 4:
        raise AppProblemError(
            status=401,
            code="REFRESH_TOKEN_INVALID",
            title="Invalid Refresh Token",
            detail="Malformed refresh token metadata.",
        )
    user_id_str, campus_id_str, device_id, state = parts
    user_id = UUID(user_id_str)
    campus_id = UUID(campus_id_str)

    current_hash = await valkey.get_active_refresh_hash(user_id_str, device_id)
    is_reuse = state == "ROTATED" or current_hash is None or not secrets.compare_digest(
        current_hash, token_sha256
    )
    if is_reuse:
        await valkey.revoke_all_refresh_tokens(user_id_str)
        async with rls_transaction(
            campus_id=campus_id,
            user_id=user_id,
            session_factory=AsyncSessionFactory,
        ) as s:
            await _append_audit_event(
                s,
                campus_id=campus_id,
                actor_user_id=user_id,
                action_code="REFRESH_REUSE_DETECTED",
                target_table="identity.users",
                target_id=user_id,
                after_state={"device_id": device_id, "revoked_all_devices": True},
            )
        raise AppProblemError(
            status=401,
            code="REFRESH_REUSE_DETECTED",
            title="Refresh Token Reuse Detected",
            detail="Previously rotated refresh token replayed; all active sessions revoked.",
        )

    await valkey.mark_refresh_rotated(
        token_sha256,
        user_id_str,
        campus_id_str,
        device_id,
        settings.refresh_token_ttl_sec,
    )

    async with rls_transaction(
        campus_id=campus_id,
        user_id=user_id,
        session_factory=AsyncSessionFactory,
    ) as s:
        user = (
            await s.execute(select(User).where(User.id == user_id, User.is_active.is_(True)))
        ).scalar_one_or_none()
        if user is None:
            raise AppProblemError(
                status=401,
                code="UNAUTHORIZED",
                title="User Inactive",
                detail="Account is no longer active.",
            )
        access_token, ttl = issue_access_token(
            user_id=user.id,
            campus_id=user.campus_id,
            role=user.base_role,
            is_minor=user.is_minor,
        )
        new_raw, new_sha256 = generate_opaque_refresh_token()
        await valkey.set_refresh_token_field(
            user_id_str,
            device_id,
            new_sha256,
            ttl_seconds=settings.refresh_token_ttl_sec,
            campus_id=campus_id_str,
        )
        return TokenPairResponse(
            access_token=access_token,
            expires_in=ttl,
            refresh_token=new_raw,
            device_id=device_id,
            user_id=user.id,
            campus_id=user.campus_id,
            role=user.base_role,
            is_minor=user.is_minor,
        )


async def bind_primary_device(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    req: DeviceBindRequest,
    valkey: ValkeyClient,
) -> DeviceBindResponse:
    """Revoke old primary device after Passkey step-up and enforce 24h attendance cooldown."""
    await _verify_passkey_assertion(
        challenge_id=req.step_up_challenge_id,
        credential=req.step_up_credential,
        expected_purposes={"login", "step_up"},
        valkey=valkey,
        expected_user_id=principal.user_id,
    )

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    try:
        pub = serialization.load_pem_public_key(req.hardware_pubkey_pem.encode("utf-8"))
        if not isinstance(pub, ec.EllipticCurvePublicKey):
            raise ValueError("Hardware key must be an ECDSA public key.")
        der_bytes = pub.public_bytes(
            encoding=serialization.Encoding.DER,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    except Exception as exc:
        raise AppProblemError(
            status=400,
            code="INVALID_HARDWARE_KEY",
            title="Invalid Hardware Public Key",
            detail="hardware_pubkey_pem must be a valid PEM-encoded ECDSA public key.",
        ) from exc

    import hashlib

    pubkey_hash = hashlib.sha256(der_bytes).hexdigest()
    now = datetime.now(UTC)
    cooldown_until = now + timedelta(hours=24)

    await session.execute(
        text(
            """
            UPDATE identity.bound_devices
            SET is_primary = false, revoked_at = :now_ts
            WHERE user_id = :uid AND is_primary = true AND revoked_at IS NULL
            """
        ),
        {"uid": principal.user_id, "now_ts": now},
    )

    device = BoundDevice(
        campus_id=principal.campus_id,
        user_id=principal.user_id,
        device_fingerprint=req.device_fingerprint,
        hardware_pubkey_hash=pubkey_hash,
        platform=req.platform,
        is_primary=True,
        cooldown_until=cooldown_until,
    )
    session.add(device)
    await session.flush()

    await _append_audit_event(
        session,
        campus_id=principal.campus_id,
        actor_user_id=principal.user_id,
        action_code="DEVICE_BOUND",
        target_table="identity.bound_devices",
        target_id=device.id,
        after_state={
            "platform": req.platform,
            "cooldown_until": cooldown_until.isoformat(),
        },
    )
    return DeviceBindResponse(
        device_id=device.id,
        platform=device.platform,
        is_primary=device.is_primary,
        cooldown_until=cooldown_until,
    )


async def record_or_revoke_dpdp_consent(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    req: DPDPConsentRequest,
) -> DPDPConsentResponse:
    """Grant or revoke India DPDP Rules 10-11 verifiable parental consent."""
    student = (
        await session.execute(select(User).where(User.id == req.student_user_id))
    ).scalar_one_or_none()
    if student is None:
        raise AppProblemError(
            status=404,
            code="STUDENT_NOT_FOUND",
            title="Student Not Found",
            detail="Target student account not found in campus tenant.",
        )

    now = datetime.now(UTC)
    if req.action == "GRANT":
        consent = ParentalConsent(
            campus_id=principal.campus_id,
            student_user_id=req.student_user_id,
            guardian_full_name=req.guardian_full_name,
            guardian_contact_hash=hash_sha256_text(req.guardian_contact),
            consent_scope=req.consent_scope,
            verification_method=req.verification_method,
            verification_token_hash=hash_sha256_text(req.verification_token),
        )
        session.add(consent)
        await session.flush()
        await _append_audit_event(
            session,
            campus_id=principal.campus_id,
            actor_user_id=principal.user_id,
            action_code="DPDP_CONSENT_GRANTED",
            target_table="identity.parental_consents",
            target_id=consent.id,
            after_state={"student_user_id": str(req.student_user_id), "scope": req.consent_scope},
        )
        return DPDPConsentResponse(
            consent_id=consent.id,
            student_user_id=consent.student_user_id,
            consent_scope=consent.consent_scope,
            active=True,
            granted_at=consent.granted_at,
            revoked_at=None,
        )

    active_rows = (
        await session.execute(
            select(ParentalConsent).where(
                ParentalConsent.student_user_id == req.student_user_id,
                ParentalConsent.consent_scope == req.consent_scope,
                ParentalConsent.revoked_at.is_(None),
            )
        )
    ).scalars().all()
    if not active_rows:
        raise AppProblemError(
            status=404,
            code="CONSENT_NOT_FOUND",
            title="Active Parental Consent Not Found",
            detail="No active parental consent exists for the specified scope.",
        )

    for row in active_rows:
        row.revoked_at = now
        row.revoked_reason = req.revoked_reason or "Revoked by guardian/authorized reviewer"

    await session.flush()
    first = active_rows[0]
    await _append_audit_event(
        session,
        campus_id=principal.campus_id,
        actor_user_id=principal.user_id,
        action_code="DPDP_CONSENT_REVOKED",
        target_table="identity.parental_consents",
        target_id=first.id,
        after_state={"student_user_id": str(req.student_user_id), "scope": req.consent_scope},
    )
    return DPDPConsentResponse(
        consent_id=first.id,
        student_user_id=first.student_user_id,
        consent_scope=first.consent_scope,
        active=False,
        granted_at=first.granted_at,
        revoked_at=now,
    )


async def issue_anon_blind_token(
    *,
    principal: AuthPrincipal,
    req: AnonTokenIssueRequest,
    valkey: ValkeyClient,
) -> AnonTokenIssueResponse:
    """Issue a one-per-cycle RSABSSA-SHA384-PSS blind signature without storing token data."""
    try:
        blinded_bytes = base64.b64decode(req.blinded_message_b64.encode("ascii"), validate=True)
    except Exception as exc:
        raise AppProblemError(
            status=400,
            code="INVALID_BLIND_COMMITMENT",
            title="Invalid Blind Commitment",
            detail="blinded_message_b64 must be valid base64.",
        ) from exc

    claimed = await valkey.claim_anon_cycle_slot(req.cycle_slug, str(principal.user_id))
    if not claimed:
        raise AppProblemError(
            status=409,
            code="ANON_TOKEN_ALREADY_CLAIMED",
            title="Cycle Token Already Issued",
            detail="Only one anonymous blind token may be issued per feedback cycle.",
        )

    priv, pub = get_anon_rsa_keys()
    try:
        sig_bytes = blind_sign(priv, blinded_bytes)
    except ValueError as exc:
        raise AppProblemError(
            status=400,
            code="INVALID_BLIND_COMMITMENT",
            title="Invalid Blind Commitment",
            detail=str(exc),
        ) from exc

    return AnonTokenIssueResponse(
        cycle_slug=req.cycle_slug,
        blind_signature_b64=base64.b64encode(sig_bytes).decode("ascii"),
        public_key_pem=serialize_public_key_pem(pub),
    )


async def issue_ws_ticket(
    *,
    principal: AuthPrincipal,
    session_id: UUID,
    valkey: ValkeyClient,
) -> tuple[str, int]:
    """Mint a 30-second single-use opaque Valkey ticket for WebSocket authentication."""
    ticket = secrets.token_urlsafe(24)
    payload = json.dumps(
        {
            "user_id": str(principal.user_id),
            "campus_id": str(principal.campus_id),
            "role": principal.role.value,
            "session_id": str(session_id),
        }
    )
    await valkey.store_ws_ticket(ticket, payload, ttl_seconds=30)
    return ticket, 30


def get_anon_public_key_info() -> tuple[str, str]:
    """Return active cycle slug and RSA public key PEM."""
    _priv, pub = get_anon_rsa_keys()
    return settings.anon_active_cycle_slug, serialize_public_key_pem(pub)


async def get_current_user_profile(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
) -> UserProfileResponse:
    """Return authenticated caller profile, campus info, active_lens, and active JIT scopes."""
    user = (
        await session.execute(
            select(User).where(User.id == principal.user_id, User.is_active.is_(True))
        )
    ).scalar_one_or_none()
    if user is None:
        raise AppProblemError(
            status=404,
            code="USER_NOT_FOUND",
            title="User Not Found",
            detail="Authenticated user record not found in campus tenant.",
        )

    campus = (
        await session.execute(select(Campus).where(Campus.id == principal.campus_id))
    ).scalar_one()

    jit_rows = (
        await session.execute(
            text(
                """
                SELECT DISTINCT scope_prefix
                FROM identity.jit_role_grants
                WHERE user_id = :uid
                  AND valid_window @> now()
                  AND NOT revoked_early
                ORDER BY scope_prefix
                """
            ),
            {"uid": principal.user_id},
        )
    ).all()

    return UserProfileResponse(
        user_id=user.id,
        campus_id=user.campus_id,
        campus_code=campus.code,
        campus_name=campus.name,
        email=user.email,
        full_name=user.full_name,
        role=user.base_role,
        is_minor=user.is_minor,
        has_lawful_guardian=user.has_lawful_guardian,
        behavioral_profiling_enabled=user.behavioral_profiling_enabled,
        active_lens=user.active_lens,
        ui_preferences=dict(user.ui_preferences or {}),
        active_jit_scopes=[str(r[0]) for r in jit_rows],
    )


async def update_user_preferences(
    *,
    principal: AuthPrincipal,
    session: AsyncSession,
    req: UpdatePreferencesRequest,
) -> UpdatePreferencesResponse:
    """Update active_lens and whitelisted ui_preferences keys (theme, density) under RLS."""
    user = (
        await session.execute(
            select(User)
            .where(User.id == principal.user_id, User.is_active.is_(True))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if user is None:
        raise AppProblemError(
            status=404,
            code="USER_NOT_FOUND",
            title="User Not Found",
            detail="Authenticated user record not found in campus tenant.",
        )

    if req.active_lens is not None:
        user.active_lens = req.active_lens

    merged_prefs = dict(user.ui_preferences or {})
    if req.ui_preferences is not None:
        if req.ui_preferences.theme is not None:
            merged_prefs["theme"] = req.ui_preferences.theme
        if req.ui_preferences.density is not None:
            merged_prefs["density"] = req.ui_preferences.density
    # Whitelist strictly safe UI preference keys
    user.ui_preferences = {
        k: v for k, v in merged_prefs.items() if k in ("theme", "density")
    }
    await session.flush()

    return UpdatePreferencesResponse(
        user_id=user.id,
        active_lens=user.active_lens,
        ui_preferences=dict(user.ui_preferences),
    )
