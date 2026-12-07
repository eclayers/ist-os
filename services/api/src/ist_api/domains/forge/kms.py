"""Envelope encryption for scoped GitHub PATs (AWS KMS ap-south-1 in prod, AES-256-GCM in dev)."""

from __future__ import annotations

import base64
import hashlib
import os

import aioboto3
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ist_api.core.config import settings


def _derive_dev_aes_key() -> bytes:
    if settings.github_pat_dev_key_b64:
        raw = base64.b64decode(settings.github_pat_dev_key_b64.encode("ascii"))
        if len(raw) == 32:
            return raw
        return hashlib.sha256(raw).digest()
    seed = f"ist-os-dev-pat:{settings.forgejo_webhook_secret}".encode()
    return hashlib.sha256(seed).digest()


async def encrypt_github_pat(plaintext_pat: str) -> str:
    """Encrypt a scoped GitHub PAT via AWS KMS (prod) or AES-256-GCM (dev/test)."""
    raw_pat = plaintext_pat.strip().encode("utf-8")
    if settings.environment == "production":
        if not settings.github_pat_kms_key_id:
            raise RuntimeError("Production requires IST_GITHUB_PAT_KMS_KEY_ID for KMS encryption.")
        session = aioboto3.Session(region_name="ap-south-1")
        async with session.client("kms", region_name="ap-south-1") as kms:
            resp = await kms.encrypt(
                KeyId=settings.github_pat_kms_key_id,
                Plaintext=raw_pat,
                EncryptionContext={"service": "ist-forge", "purpose": "github-mirror-pat"},
            )
            blob = bytes(resp["CiphertextBlob"])
            return "kms:" + base64.b64encode(blob).decode("ascii")

    key = _derive_dev_aes_key()
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, raw_pat, b"ist-forge-github-pat")
    return "aesgcm:" + base64.b64encode(nonce + ct).decode("ascii")
