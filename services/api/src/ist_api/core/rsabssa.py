"""RFC 9474 RSABSSA-SHA384-PSS blind signature implementation (issuer + client helpers)."""

from __future__ import annotations

import hashlib
import math
import secrets
from dataclasses import dataclass

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

_HASH_LEN = 48  # SHA-384 digest length
_SALT_LEN = 48  # RFC 9474 RSABSSA-SHA384-PSS salt length


def _mgf1_sha384(seed: bytes, mask_len: int) -> bytes:
    counter = 0
    output = bytearray()
    while len(output) < mask_len:
        c_bytes = counter.to_bytes(4, "big")
        output.extend(hashlib.sha384(seed + c_bytes).digest())
        counter += 1
    return bytes(output[:mask_len])


def _emsa_pss_encode_sha384(msg: bytes, embits: int) -> bytes:
    """Encode message using EMSA-PSS (SHA-384, MGF1-SHA384, sLen=48) per RFC 8017 / RFC 9474."""
    m_hash = hashlib.sha384(msg).digest()
    em_len = (embits + 7) // 8
    if em_len < _HASH_LEN + _SALT_LEN + 2:
        raise ValueError("Encoding error: modulus too small for RSABSSA-SHA384-PSS.")

    salt = secrets.token_bytes(_SALT_LEN)
    m_prime = (b"\x00" * 8) + m_hash + salt
    h = hashlib.sha384(m_prime).digest()
    ps = b"\x00" * (em_len - _SALT_LEN - _HASH_LEN - 2)
    db = ps + b"\x01" + salt
    db_mask = _mgf1_sha384(h, em_len - _HASH_LEN - 1)
    masked_db = bytes(a ^ b for a, b in zip(db, db_mask, strict=True))

    top_unused_bits = (8 * em_len) - embits
    first_mask = 0xFF >> top_unused_bits
    masked_db = bytes([masked_db[0] & first_mask]) + masked_db[1:]
    return masked_db + h + b"\xbc"


@dataclass(frozen=True, slots=True)
class BlindedRequest:
    """Client-side blinded RSABSSA state held locally until unblinding."""

    blinded_msg: bytes
    inv_r: int
    modulus_bytes: int


def blind_message(public_key: rsa.RSAPublicKey, message: bytes) -> BlindedRequest:
    """Blind a client token using RFC 9474 RSABSSA-SHA384-PSS with gcd(r, n) == 1."""
    pub_numbers = public_key.public_numbers()
    n = pub_numbers.n
    e = pub_numbers.e
    mod_bits = public_key.key_size
    if mod_bits < 2048:
        raise ValueError("RSA key size must be >= 2048 bits for RSABSSA-SHA384-PSS.")
    k = (mod_bits + 7) // 8
    em = _emsa_pss_encode_sha384(message, mod_bits - 1)
    m = int.from_bytes(em, "big")
    if math.gcd(m, n) != 1:
        raise ValueError("Message representative is not coprime to modulus.")

    while True:
        r = secrets.randbelow(n - 2) + 2
        if math.gcd(r, n) == 1:
            break

    inv_r = pow(r, -1, n)
    blinded = (m * pow(r, e, n)) % n
    return BlindedRequest(
        blinded_msg=blinded.to_bytes(k, "big"),
        inv_r=inv_r,
        modulus_bytes=k,
    )


def blind_sign(private_key: rsa.RSAPrivateKey, blinded_msg: bytes) -> bytes:
    """Sign a blinded message representative without learning the underlying token."""
    pub_numbers = private_key.public_key().public_numbers()
    priv_numbers = private_key.private_numbers()
    n = pub_numbers.n
    e = pub_numbers.e
    d = priv_numbers.d
    k = (private_key.key_size + 7) // 8

    if len(blinded_msg) != k:
        raise ValueError("Invalid blinded message byte length.")
    blinded_int = int.from_bytes(blinded_msg, "big")
    if not (1 < blinded_int < n) or math.gcd(blinded_int, n) != 1:
        raise ValueError("Blinded message outside valid RSA multiplicative group.")

    blind_sig_int = pow(blinded_int, d, n)
    if pow(blind_sig_int, e, n) != blinded_int:
        raise ValueError("RSA blind signature consistency check failed.")
    return blind_sig_int.to_bytes(k, "big")


def finalize_signature(
    public_key: rsa.RSAPublicKey,
    message: bytes,
    blind_sig: bytes,
    state: BlindedRequest,
) -> bytes:
    """Unblind server signature and verify RSASSA-PSS-SHA384 before returning token proof."""
    pub_numbers = public_key.public_numbers()
    n = pub_numbers.n
    if len(blind_sig) != state.modulus_bytes:
        raise ValueError("Invalid blind signature length.")
    s_blind = int.from_bytes(blind_sig, "big")
    s_unblinded = (s_blind * state.inv_r) % n
    sig_bytes = s_unblinded.to_bytes(state.modulus_bytes, "big")
    public_key.verify(
        sig_bytes,
        message,
        padding.PSS(mgf=padding.MGF1(hashes.SHA384()), salt_length=_SALT_LEN),
        hashes.SHA384(),
    )
    return sig_bytes


def serialize_public_key_pem(public_key: rsa.RSAPublicKey) -> str:
    """Export RSA public key in PEM SubjectPublicKeyInfo format."""
    return public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
