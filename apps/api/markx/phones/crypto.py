"""What a message to a phone is locked with (D-203): RFC 8291, 8188 and 8292.

The browser makes a pair of keys and a secret of its own and gives MarkX the public one and the
secret. Every message is encrypted to them, so that the browser maker's own service, which carries
it, reads nothing of it. And MarkX signs each request with the server's key (`MARKX_PUSH_KEY`): a
phone takes news only from the server whose key it was given when its owner said yes.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from datetime import datetime
from functools import cache

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

CURVE = ec.SECP256R1()
# The order of the curve's group: a private key is a number from 1 to below it.
_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
POINT_BYTES = 65
SECRET_BYTES = 16
RECORD_SIZE = 4096
# What fits into one message: the record without its head (16+4+1+65), its tag and its end mark.
MOST_BYTES = RECORD_SIZE - 86 - 16 - 1


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    return base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)


def _point(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


@cache
def server_key(raw: bytes) -> ec.EllipticCurvePrivateKey:
    """The server's key from its 32 random bytes."""
    if len(raw) != 32:
        raise ValueError("the key for news on phones has 32 bytes")
    return ec.derive_private_key(int.from_bytes(raw) % (_ORDER - 1) + 1, CURVE)


def public_point(key: ec.EllipticCurvePrivateKey) -> bytes:
    return _point(key.public_key())


def key_ref(key: ec.EllipticCurvePrivateKey) -> str:
    """Which key it is, short enough to stand with every phone."""
    return hashlib.sha256(public_point(key)).hexdigest()[:16]


def is_point(raw: bytes) -> bool:
    if len(raw) != POINT_BYTES:
        return False
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(CURVE, raw)
    except ValueError:
        return False
    return True


def _hkdf(salt: bytes, secret: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(secret)


def encrypt(
    said: bytes, *, point: bytes, secret: bytes,
    once: ec.EllipticCurvePrivateKey | None = None, salt: bytes | None = None,
) -> bytes:  # fmt: skip
    """`said` for the browser with this public point and secret, in one record (aes128gcm).
    `once` and `salt` are new for every message; given only by the test of the standard's own
    example."""
    if len(said) > MOST_BYTES:
        raise ValueError("too long for a message to a phone")
    once = once or ec.generate_private_key(CURVE)
    salt = salt or os.urandom(16)
    theirs = ec.EllipticCurvePublicKey.from_encoded_point(CURVE, point)
    ours = public_point(once)
    shared = once.exchange(ec.ECDH(), theirs)
    material = _hkdf(secret, shared, b"WebPush: info\x00" + point + ours, 32)
    key = _hkdf(salt, material, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, material, b"Content-Encoding: nonce\x00", 12)
    head = salt + RECORD_SIZE.to_bytes(4) + bytes([len(ours)]) + ours
    return head + AESGCM(key).encrypt(nonce, said + b"\x02", None)


def _json(value: dict[str, object]) -> str:
    return b64(json.dumps(value, separators=(",", ":")).encode())


def authorization(
    key: ec.EllipticCurvePrivateKey, *, audience: str, subject: str, until: datetime
) -> str:
    """The header that says who sends (RFC 8292): for this one service, for some hours."""
    signed = (
        _json({"typ": "JWT", "alg": "ES256"})
        + "."
        + _json({"aud": audience, "exp": int(until.timestamp()), "sub": subject})
    )
    r, s = decode_dss_signature(key.sign(signed.encode(), ec.ECDSA(hashes.SHA256())))
    token = f"{signed}.{b64(r.to_bytes(32) + s.to_bytes(32))}"
    return f"vapid t={token}, k={b64(public_point(key))}"
