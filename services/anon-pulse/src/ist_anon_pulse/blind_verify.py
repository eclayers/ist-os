"""RFC 9474 RSABSSA-SHA384-PSS verification and spent_blind_tokens replay prevention."""

from __future__ import annotations

import base64
import hashlib

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

_SALT_LEN = 48  # RFC 9474 RSABSSA-SHA384-PSS salt length


class BlindTokenError(Exception):
    """Raised on invalid signature or already-spent blind token."""

    def __init__(self, *, status: int, code: str, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail


def load_rsa_public_key(pem: str) -> rsa.RSAPublicKey:
    """Parse PEM-encoded 2048+ bit RSA public key."""
    pub = serialization.load_pem_public_key(pem.encode("utf-8"))
    if not isinstance(pub, rsa.RSAPublicKey):
        raise ValueError("Configured anon-pulse verification key must be RSA.")
    if pub.key_size < 2048:
        raise ValueError("RSA key size must be >= 2048 bits.")
    return pub


def verify_rsabssa_sha384_pss(
    *,
    public_key: rsa.RSAPublicKey,
    token_bytes: bytes,
    signature_bytes: bytes,
) -> None:
    """Verify RFC 9474 RSABSSA-SHA384-PSS unblinded signature."""
    try:
        public_key.verify(
            signature_bytes,
            token_bytes,
            padding.PSS(mgf=padding.MGF1(hashes.SHA384()), salt_length=_SALT_LEN),
            hashes.SHA384(),
        )
    except InvalidSignature as exc:
        raise BlindTokenError(
            status=401,
            code="INVALID_BLIND_SIGNATURE",
            detail="RSABSSA-SHA384-PSS blind signature verification failed.",
        ) from exc


async def verify_and_spend_blind_token(
    session: AsyncSession,
    *,
    public_key_pem: str,
    cycle_slug: str,
    token_b64: str,
    signature_b64: str,
) -> str:
    """Verify RSABSSA-SHA384-PSS proof and mark spent in anon_vault.spent_blind_tokens."""
    try:
        token_bytes = base64.b64decode(token_b64.encode("ascii"), validate=True)
        signature_bytes = base64.b64decode(signature_b64.encode("ascii"), validate=True)
        public_key = load_rsa_public_key(public_key_pem)
    except Exception as exc:
        raise BlindTokenError(
            status=400,
            code="MALFORMED_BLIND_TOKEN",
            detail="Token, signature, or verification key is malformed.",
        ) from exc

    verify_rsabssa_sha384_pss(
        public_key=public_key,
        token_bytes=token_bytes,
        signature_bytes=signature_bytes,
    )

    token_sha256 = hashlib.sha256(token_bytes).hexdigest()
    try:
        await session.execute(
            text(
                """
                INSERT INTO anon_vault.spent_blind_tokens (token_sha256, cycle_slug)
                VALUES (:tok, :cycle)
                """
            ),
            {"tok": token_sha256, "cycle": cycle_slug},
        )
    except IntegrityError as exc:
        orig = getattr(exc, "orig", None)
        if getattr(orig, "sqlstate", None) == "23505":
            raise BlindTokenError(
                status=409,
                code="BLIND_TOKEN_ALREADY_SPENT",
                detail="This blind token has already been redeemed.",
            ) from exc
        raise
    return token_sha256
