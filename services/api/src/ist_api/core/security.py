"""Asymmetric Ed25519 JWT, WebAuthn 3.0.1 RP, ECDSA device verification, and RSA blind keys."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any
from uuid import UUID, uuid4

import jwt
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa
from fastapi import Request
from jwt import PyJWTError

from ist_api.core.config import settings
from ist_api.core.errors import AppProblemError
from ist_api.domains.identity.models import RoleTier

_MAX_JWT_BYTES = 4096
_MAX_HEADER_JSON_BYTES = 1024
_MAX_JSON_DEPTH = 4


@dataclass(frozen=True, slots=True)
class AuthPrincipal:
    """Verified caller identity extracted strictly from an Ed25519 JWT."""

    user_id: UUID
    campus_id: UUID
    role: RoleTier
    is_minor: bool
    session_epoch: int
    cross_campus_allowed: bool
    jti: str


@dataclass(frozen=True, slots=True)
class Ed25519KeyRing:
    """In-memory Ed25519 signing/verifying keypair."""

    kid: str
    private_key: ed25519.Ed25519PrivateKey
    public_key: ed25519.Ed25519PublicKey


@lru_cache(maxsize=1)
def get_ed25519_keyring() -> Ed25519KeyRing:
    """Load configured Ed25519 PEM keys, or generate a dev keypair outside production."""
    if settings.jwt_ed25519_private_key_pem and settings.jwt_ed25519_public_key_pem:
        priv = serialization.load_pem_private_key(
            settings.jwt_ed25519_private_key_pem.encode("utf-8"), password=None
        )
        pub = serialization.load_pem_public_key(
            settings.jwt_ed25519_public_key_pem.encode("utf-8")
        )
        if not isinstance(priv, ed25519.Ed25519PrivateKey) or not isinstance(
            pub, ed25519.Ed25519PublicKey
        ):
            raise ValueError("Configured JWT keys must be Ed25519.")
        return Ed25519KeyRing(kid=settings.jwt_key_id, private_key=priv, public_key=pub)

    if settings.environment == "production":
        raise RuntimeError("Production requires explicit Ed25519 JWT keys.")

    priv = ed25519.Ed25519PrivateKey.generate()
    return Ed25519KeyRing(
        kid=settings.jwt_key_id,
        private_key=priv,
        public_key=priv.public_key(),
    )


@lru_cache(maxsize=1)
def get_anon_rsa_keys() -> tuple[rsa.RSAPrivateKey, rsa.RSAPublicKey]:
    """Load or generate (dev only) 2048-bit RSA blind-signing keypair for Anon-Pulse."""
    if settings.anon_rsa_private_key_pem:
        priv = serialization.load_pem_private_key(
            settings.anon_rsa_private_key_pem.encode("utf-8"), password=None
        )
        if not isinstance(priv, rsa.RSAPrivateKey):
            raise ValueError("Anon-Pulse signing key must be RSA.")
        return priv, priv.public_key()

    if settings.environment == "production":
        raise RuntimeError("Production requires explicit IST_ANON_RSA_PRIVATE_KEY_PEM.")

    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return priv, priv.public_key()


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode_strict(segment: str) -> bytes:
    if not segment:
        raise ValueError("Empty JWT segment.")
    padded = segment + ("=" * ((4 - len(segment) % 4) % 4))
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def _check_json_depth(raw_bytes: bytes, max_depth: int = _MAX_JSON_DEPTH) -> Any:
    """Reject UTF-8 BOMs and deeply nested JSON structures before jwt.decode."""
    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        raise ValueError("UTF-8 BOM prohibited in JWT segment.")
    decoded_text = raw_bytes.decode("utf-8")
    if decoded_text.startswith("\ufeff"):
        raise ValueError("UTF-8 BOM prohibited in JWT segment.")

    depth = 0
    in_string = False
    escaped = False
    for ch in decoded_text:
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_string:
            escaped = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if not in_string and ch in "{[":
            depth += 1
            if depth > max_depth:
                raise ValueError("JSON nesting depth exceeds security limit.")
        elif not in_string and ch in "}]":
            depth -= 1

    return json.loads(decoded_text)


def get_jwks_payload() -> dict[str, list[dict[str, str]]]:
    """Build JWKS response containing the active Ed25519 public key."""
    ring = get_ed25519_keyring()
    raw_pub = ring.public_key.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return {
        "keys": [
            {
                "kty": "OKP",
                "crv": "Ed25519",
                "alg": "EdDSA",
                "use": "sig",
                "kid": ring.kid,
                "x": _b64url_encode(raw_pub),
            }
        ]
    }


def issue_access_token(
    *,
    user_id: UUID,
    campus_id: UUID,
    role: RoleTier,
    is_minor: bool,
    session_epoch: int = 1,
    cross_campus_allowed: bool | None = None,
    ttl_seconds: int | None = None,
) -> tuple[str, int]:
    """Mint a short-lived Ed25519 (EdDSA) JWT access token."""
    ring = get_ed25519_keyring()
    now = datetime.now(UTC)
    ttl = settings.access_token_ttl_sec if ttl_seconds is None else ttl_seconds
    exp = now + timedelta(seconds=ttl)
    allow_xc = (
        role == RoleTier.EXEC_MANAGEMENT
        if cross_campus_allowed is None
        else cross_campus_allowed
    )

    claims: dict[str, Any] = {
        "sub": str(user_id),
        "cid": str(campus_id),
        "role": role.value,
        "minor": is_minor,
        "ver": session_epoch,
        "xc": allow_xc,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "jti": uuid4().hex,
    }
    token = jwt.encode(
        claims,
        ring.private_key,
        algorithm="EdDSA",
        headers={"kid": ring.kid, "typ": "JWT"},
    )
    return token, ttl


def issue_hocuspocus_room_token(
    *,
    user_id: UUID,
    user_campus_id: UUID,
    room_id: UUID,
    room_campus_id: UUID,
    room_mode: str,
    can_write: bool = True,
    is_cross_campus: bool = False,
    ttl_seconds: int = 3600,
) -> tuple[str, int]:
    """Mint a short-lived Ed25519 JWT for Hocuspocus 4.9.0 authentication & RLS persistence."""
    ring = get_ed25519_keyring()
    now = datetime.now(UTC)
    exp = now + timedelta(seconds=ttl_seconds)
    claims: dict[str, Any] = {
        "aud": "hocuspocus-room",
        "sub": str(user_id),
        "cid": str(user_campus_id),
        "room_id": str(room_id),
        "room_campus_id": str(room_campus_id),
        "room_mode": room_mode,
        "can_write": can_write,
        "xc": is_cross_campus,
        "dpdp_verified": True,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "jti": uuid4().hex,
    }
    token = jwt.encode(
        claims,
        ring.private_key,
        algorithm="EdDSA",
        headers={"kid": ring.kid, "typ": "JWT"},
    )
    return token, ttl_seconds


def decode_access_token(token: str) -> AuthPrincipal:
    """Strictly verify an Ed25519 JWT; reject HS*, UTF-8 BOM, and deep JSON with clean 401."""
    try:
        if not token or len(token) > _MAX_JWT_BYTES:
            raise ValueError("Invalid token length.")
        parts = token.split(".")
        if len(parts) != 3:
            raise ValueError("Malformed JWT structure.")

        header_bytes = _b64url_decode_strict(parts[0])
        if len(header_bytes) > _MAX_HEADER_JSON_BYTES:
            raise ValueError("Oversized JWT header.")
        header = _check_json_depth(header_bytes)
        if not isinstance(header, dict):
            raise ValueError("JWT header must be a JSON object.")
        if header.get("alg") != "EdDSA":
            raise ValueError("Only EdDSA (Ed25519) JWTs are accepted.")
        if "jwk" in header:
            raise ValueError("Embedded JWK headers are prohibited.")

        payload_bytes = _b64url_decode_strict(parts[1])
        _check_json_depth(payload_bytes)

        ring = get_ed25519_keyring()
        claims = jwt.decode(
            token,
            ring.public_key,
            algorithms=["EdDSA"],
            options={
                "require": ["exp", "sub", "cid", "role", "ver", "jti"],
                "verify_signature": True,
                "verify_exp": True,
            },
        )

        role = RoleTier(str(claims["role"]))
        user_id = UUID(str(claims["sub"]))
        campus_id = UUID(str(claims["cid"]))
        is_minor = bool(claims.get("minor", False))
        session_epoch = int(claims["ver"])
        cross_campus = bool(claims.get("xc", False)) and role == RoleTier.EXEC_MANAGEMENT
        return AuthPrincipal(
            user_id=user_id,
            campus_id=campus_id,
            role=role,
            is_minor=is_minor,
            session_epoch=session_epoch,
            cross_campus_allowed=cross_campus,
            jti=str(claims["jti"]),
        )
    except (PyJWTError, ValueError, KeyError, TypeError, UnicodeError, RecursionError) as exc:
        raise AppProblemError(
            status=401,
            code="UNAUTHORIZED",
            title="Authentication Required",
            detail="Invalid or expired access token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def extract_bearer_or_cookie_token(request: Request) -> str:
    """Extract access token from Bearer header, or HttpOnly cookie strictly on /sse/* routes."""
    auth_header = request.headers.get("authorization", "")
    if auth_header:
        scheme, _, value = auth_header.partition(" ")
        if scheme.lower() == "bearer" and value.strip():
            return value.strip()
    if request.url.path.startswith("/sse/"):
        cookie_token = request.cookies.get("ist_access_token", "").strip()
        if cookie_token:
            return cookie_token
    raise AppProblemError(
        status=401,
        code="UNAUTHORIZED",
        title="Authentication Required",
        detail="Missing bearer token or SSE session cookie.",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_principal(request: Request) -> AuthPrincipal:
    """FastAPI dependency returning verified Ed25519 AuthPrincipal."""
    token = extract_bearer_or_cookie_token(request)
    return decode_access_token(token)


def generate_opaque_refresh_token() -> tuple[str, str]:
    """Generate a 256-bit opaque refresh token and its SHA-256 hex digest."""
    raw = secrets.token_urlsafe(32)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return raw, digest


def hash_sha256_text(value: str) -> str:
    """Return hex SHA-256 digest of a UTF-8 string."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def verify_ecdsa_device_signature(
    *,
    public_key_pem: str,
    expected_pubkey_hash: str,
    payload: bytes,
    signature_b64: str,
) -> bool:
    """Verify ECDSA SHA-256 signature against hardware_pubkey_hash stored in bound_devices."""
    try:
        pub = serialization.load_pem_public_key(public_key_pem.encode("utf-8"))
        if not isinstance(pub, ec.EllipticCurvePublicKey):
            return False
        der_bytes = pub.public_bytes(
            encoding=serialization.Encoding.DER,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        computed_hash = hashlib.sha256(der_bytes).hexdigest()
        if not secrets.compare_digest(computed_hash, expected_pubkey_hash):
            return False
        sig_bytes = base64.b64decode(signature_b64.encode("ascii"), validate=True)
        pub.verify(sig_bytes, payload, ec.ECDSA(hashes.SHA256()))
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False
