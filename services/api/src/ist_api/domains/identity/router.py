"""Identity FastAPI router: Passkeys, Ed25519 JWT, Device Bind, DPDP Consent, Blind Tokens."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from ist_api.core.config import settings
from ist_api.core.db import get_rls_session
from ist_api.core.deps import get_valkey
from ist_api.core.errors import AppProblemError
from ist_api.core.guards import require_dpdp_consent, require_jit_perm, require_roles
from ist_api.core.rsabssa import serialize_public_key_pem
from ist_api.core.security import AuthPrincipal, get_current_principal, get_jwks_payload
from ist_api.core.valkey import ValkeyClient
from ist_api.domains.identity import service
from ist_api.domains.identity.models import RoleTier
from ist_api.domains.identity.schemas import (
    AnonPublicKeyResponse,
    AnonTokenIssueRequest,
    AnonTokenIssueResponse,
    DeviceBindRequest,
    DeviceBindResponse,
    DPDPConsentRequest,
    DPDPConsentResponse,
    DPDPEntitlementResponse,
    JitCheckResponse,
    LogoutRequest,
    OIDCBootstrapRequest,
    OIDCBootstrapResponse,
    PasskeyLoginOptionsRequest,
    PasskeyOptionsResponse,
    PasskeyRegisterOptionsRequest,
    PasskeyRegisterVerifyRequest,
    PasskeyRegisterVerifyResponse,
    PasskeyVerifyRequest,
    RefreshTokenRequest,
    TokenPairResponse,
    UpdatePreferencesRequest,
    UpdatePreferencesResponse,
    UserProfileResponse,
    WSTicketRequest,
    WSTicketResponse,
)

router = APIRouter(prefix="/api/v1/identity", tags=["identity"])


def _set_auth_cookies(response: Response, tokens: TokenPairResponse) -> None:
    response.set_cookie(
        key="ist_access_token",
        value=tokens.access_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        max_age=tokens.expires_in,
        path="/sse",
    )
    response.set_cookie(
        key="ist_refresh_token",
        value=tokens.refresh_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        max_age=settings.refresh_token_ttl_sec,
        path="/api/v1/identity/auth",
    )


@router.get("/auth/.well-known/jwks.json")
async def jwks_endpoint() -> dict[str, Any]:
    """Expose Ed25519 JWKS public keys for token verification."""
    return get_jwks_payload()


@router.post("/auth/oidc/bootstrap", response_model=OIDCBootstrapResponse)
async def oidc_bootstrap_route(req: OIDCBootstrapRequest) -> OIDCBootstrapResponse:
    """Verify institutional OIDC bootstrap (fail-closed in production)."""
    return await service.oidc_bootstrap(req)


@router.post("/auth/passkey/register/options", response_model=PasskeyOptionsResponse)
async def passkey_register_options_route(
    req: PasskeyRegisterOptionsRequest,
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> PasskeyOptionsResponse:
    """Generate WebAuthn 3.0.1 registration options."""
    return await service.generate_passkey_register_options(req, valkey)


@router.post("/auth/passkey/register/verify", response_model=PasskeyRegisterVerifyResponse)
async def passkey_register_verify_route(
    req: PasskeyRegisterVerifyRequest,
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> PasskeyRegisterVerifyResponse:
    """Verify WebAuthn 3.0.1 attestation and store passkey."""
    return await service.verify_passkey_register(req, valkey)


@router.post("/auth/passkey/login/options", response_model=PasskeyOptionsResponse)
async def passkey_login_options_route(
    req: PasskeyLoginOptionsRequest,
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> PasskeyOptionsResponse:
    """Generate WebAuthn 3.0.1 assertion challenge."""
    return await service.generate_passkey_login_options(req, valkey, purpose="login")


@router.post("/auth/passkey/verify", response_model=TokenPairResponse)
async def passkey_verify_route(
    req: PasskeyVerifyRequest,
    response: Response,
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> TokenPairResponse:
    """Verify WebAuthn 3.0.1 assertion + monotonic sign_count, mint Ed25519 JWT + HEXPIRE."""
    tokens = await service.verify_passkey_login(req, valkey)
    _set_auth_cookies(response, tokens)
    return tokens


@router.post("/auth/refresh", response_model=TokenPairResponse)
async def refresh_token_route(
    request: Request,
    response: Response,
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
    req: RefreshTokenRequest | None = None,
) -> TokenPairResponse:
    """Rotate refresh token via Valkey HEXPIRE; trigger reuse-detection panic on replay."""
    raw = (req.refresh_token if req else None) or request.cookies.get("ist_refresh_token")
    if not raw:
        raise AppProblemError(
            status=401,
            code="REFRESH_TOKEN_REQUIRED",
            title="Refresh Token Missing",
            detail="Provide refresh_token in body or HttpOnly cookie.",
        )
    tokens = await service.rotate_refresh_token(raw, valkey)
    _set_auth_cookies(response, tokens)
    return tokens


@router.post("/auth/logout")
async def logout_route(
    req: LogoutRequest,
    response: Response,
    principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> dict[str, bool]:
    """Revoke active device refresh token hash and clear cookies."""
    await valkey.revoke_device_refresh_token(str(principal.user_id), req.device_id)
    response.delete_cookie(
        "ist_access_token",
        path="/sse",
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
    )
    response.delete_cookie(
        "ist_refresh_token",
        path="/api/v1/identity/auth",
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
    )
    return {"logged_out": True}


@router.get("/me", response_model=UserProfileResponse)
async def get_me_route(
    principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> UserProfileResponse:
    """Return authenticated user profile, active operational lens, and JIT grants."""
    return await service.get_current_user_profile(principal=principal, session=session)


@router.patch("/preferences", response_model=UpdatePreferencesResponse)
async def update_preferences_route(
    req: UpdatePreferencesRequest,
    principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> UpdatePreferencesResponse:
    """Persist user's operational lens and whitelisted UI preferences."""
    return await service.update_user_preferences(principal=principal, session=session, req=req)


@router.post("/devices/bind", response_model=DeviceBindResponse)
async def bind_device_route(
    req: DeviceBindRequest,
    principal: Annotated[AuthPrincipal, Depends(require_roles(RoleTier.STUDENT, RoleTier.CR_LEAD))],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> DeviceBindResponse:
    """Revoke previous primary device and bind new hardware key with 24h swap cooldown."""
    return await service.bind_primary_device(
        principal=principal,
        session=session,
        req=req,
        valkey=valkey,
    )


@router.post("/dpdp/consent", response_model=DPDPConsentResponse)
async def dpdp_consent_route(
    req: DPDPConsentRequest,
    principal: Annotated[
        AuthPrincipal,
        Depends(
            require_roles(
                RoleTier.EXTERNAL_SCOPED,
                RoleTier.CAMPUS_OPS,
                RoleTier.HOD_DEAN,
            )
        ),
    ],
    session: Annotated[AsyncSession, Depends(get_rls_session)],
) -> DPDPConsentResponse:
    """Record or revoke verifiable parental/guardian consent per India DPDP Rules 10-11."""
    return await service.record_or_revoke_dpdp_consent(
        principal=principal,
        session=session,
        req=req,
    )


@router.get("/dpdp/entitlements/pulse-social", response_model=DPDPEntitlementResponse)
async def dpdp_pulse_entitlement_route(
    principal: Annotated[AuthPrincipal, Depends(require_dpdp_consent("PULSE_SOCIAL"))],
) -> DPDPEntitlementResponse:
    """Verify DPDP parental consent entitlement for Pulse Social routes."""
    return DPDPEntitlementResponse(allowed=True, scope="PULSE_SOCIAL", user_id=principal.user_id)


@router.get("/dpdp/entitlements/live-rooms", response_model=DPDPEntitlementResponse)
async def dpdp_live_rooms_entitlement_route(
    principal: Annotated[AuthPrincipal, Depends(require_dpdp_consent("LIVE_ROOMS"))],
) -> DPDPEntitlementResponse:
    """Verify DPDP parental consent entitlement for Live Rooms routes."""
    return DPDPEntitlementResponse(allowed=True, scope="LIVE_ROOMS", user_id=principal.user_id)


@router.get("/jit/check", response_model=JitCheckResponse)
async def jit_marshal_check_route(
    principal: Annotated[
        AuthPrincipal,
        Depends(require_jit_perm("EVENT_MARSHAL", "event:marshal")),
    ],
) -> JitCheckResponse:
    """Verify active GiST JIT EVENT_MARSHAL privilege window."""
    return JitCheckResponse(
        allowed=True,
        scope_prefix="EVENT_MARSHAL",
        user_id=principal.user_id,
    )


@router.post("/ws-ticket", response_model=WSTicketResponse)
async def ws_ticket_route(
    req: WSTicketRequest,
    principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> WSTicketResponse:
    """Mint a 30s single-use opaque Valkey ticket for WebSocket authentication."""
    ticket, ttl = await service.issue_ws_ticket(
        principal=principal,
        session_id=req.session_id,
        valkey=valkey,
    )
    return WSTicketResponse(ws_ticket=ticket, expires_in=ttl)


@router.post("/anon-token/issue", response_model=AnonTokenIssueResponse)
async def anon_token_issue_route(
    req: AnonTokenIssueRequest,
    principal: Annotated[AuthPrincipal, Depends(require_roles(RoleTier.STUDENT, RoleTier.CR_LEAD))],
    _session: Annotated[AsyncSession, Depends(get_rls_session)],
    valkey: Annotated[ValkeyClient, Depends(get_valkey)],
) -> AnonTokenIssueResponse:
    """Sign an RSABSSA-SHA384-PSS blinded token commitment (max 1 per student per cycle)."""
    return await service.issue_anon_blind_token(
        principal=principal,
        req=req,
        valkey=valkey,
    )


@router.get("/anon-token/public-key", response_model=AnonPublicKeyResponse)
async def anon_token_public_key_route() -> AnonPublicKeyResponse:
    """Return active cycle RSA blind-signing public key PEM."""
    cycle, pem = service.get_anon_public_key_info()
    return AnonPublicKeyResponse(cycle_slug=cycle, public_key_pem=pem)


def _unused_export_check() -> str:
    return serialize_public_key_pem.__name__
