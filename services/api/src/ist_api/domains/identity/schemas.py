"""Pydantic 2.14.4 schemas for Identity, WebAuthn 3.0.1, Device Binding, DPDP & Blind Tokens."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from ist_api.domains.identity.models import RoleTier, WorkspaceLens


class OIDCBootstrapRequest(BaseModel):
    campus_id: UUID
    id_token: str | None = None
    dev_email: str | None = None


class OIDCBootstrapResponse(BaseModel):
    user_id: UUID
    campus_id: UUID
    email: str
    full_name: str
    role: RoleTier
    is_minor: bool
    has_passkey: bool


class PasskeyRegisterOptionsRequest(BaseModel):
    campus_id: UUID
    user_id: UUID


class PasskeyLoginOptionsRequest(BaseModel):
    campus_id: UUID
    email: str | None = None
    user_id: UUID | None = None


class PasskeyOptionsResponse(BaseModel):
    challenge_id: str
    options: dict[str, Any]


class PasskeyRegisterVerifyRequest(BaseModel):
    challenge_id: str
    credential: dict[str, Any]
    device_label: str | None = Field(default=None, max_length=120)


class PasskeyRegisterVerifyResponse(BaseModel):
    passkey_id: UUID
    credential_id_b64: str
    sign_count: int


class PasskeyVerifyRequest(BaseModel):
    challenge_id: str
    credential: dict[str, Any]
    device_id: str = Field(default="web-primary", min_length=1, max_length=128)


class TokenPairResponse(BaseModel):
    access_token: str
    token_type: Literal["Bearer"] = "Bearer"
    expires_in: int
    refresh_token: str
    device_id: str
    user_id: UUID
    campus_id: UUID
    role: RoleTier
    is_minor: bool


class RefreshTokenRequest(BaseModel):
    refresh_token: str | None = None


class LogoutRequest(BaseModel):
    device_id: str = Field(default="web-primary", min_length=1, max_length=128)


class DeviceBindRequest(BaseModel):
    device_fingerprint: str = Field(min_length=8, max_length=256)
    hardware_pubkey_pem: str = Field(min_length=32, max_length=4096)
    platform: Literal["ANDROID_STRONGBOX", "IOS_SECURE_ENCLAVE", "WEB_PASSKEY"]
    step_up_challenge_id: str
    step_up_credential: dict[str, Any]


class DeviceBindResponse(BaseModel):
    device_id: UUID
    platform: str
    is_primary: bool
    cooldown_until: datetime


class DPDPConsentRequest(BaseModel):
    student_user_id: UUID
    action: Literal["GRANT", "REVOKE"]
    consent_scope: Literal["PULSE_SOCIAL", "LIVE_ROOMS", "ALL_NON_ACADEMIC"]
    guardian_full_name: str = Field(min_length=2, max_length=160)
    guardian_contact: str = Field(min_length=5, max_length=160)
    verification_method: Literal["DIGILOCKER_TOKEN", "VERIFIED_ADULT_ACCOUNT"]
    verification_token: str = Field(min_length=8, max_length=512)
    revoked_reason: str | None = Field(default=None, max_length=300)


class DPDPConsentResponse(BaseModel):
    consent_id: UUID
    student_user_id: UUID
    consent_scope: str
    active: bool
    granted_at: datetime
    revoked_at: datetime | None = None


class DPDPEntitlementResponse(BaseModel):
    allowed: bool
    scope: str
    user_id: UUID


class JitCheckResponse(BaseModel):
    allowed: bool
    scope_prefix: str
    user_id: UUID


class WSTicketRequest(BaseModel):
    session_id: UUID


class WSTicketResponse(BaseModel):
    ws_ticket: str
    expires_in: int


class AnonTokenIssueRequest(BaseModel):
    cycle_slug: str = Field(min_length=3, max_length=32)
    blinded_message_b64: str = Field(min_length=16, max_length=2048)


class AnonTokenIssueResponse(BaseModel):
    cycle_slug: str
    blind_signature_b64: str
    public_key_pem: str


class AnonPublicKeyResponse(BaseModel):
    cycle_slug: str
    public_key_pem: str


class UIPreferencesPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    theme: Literal["dark", "light"] | None = None
    density: Literal["compact", "comfortable"] | None = None


class UserProfileResponse(BaseModel):
    user_id: UUID
    campus_id: UUID
    campus_code: str
    campus_name: str
    email: str
    full_name: str
    role: RoleTier
    is_minor: bool
    has_lawful_guardian: bool
    behavioral_profiling_enabled: bool
    active_lens: WorkspaceLens
    ui_preferences: dict[str, Any]
    active_jit_scopes: list[str]


class UpdatePreferencesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    active_lens: WorkspaceLens | None = None
    ui_preferences: UIPreferencesPayload | None = None


class UpdatePreferencesResponse(BaseModel):
    user_id: UUID
    active_lens: WorkspaceLens
    ui_preferences: dict[str, Any]
