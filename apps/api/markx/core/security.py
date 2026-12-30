"""Hashing, signing and encryption primitives.

* High-entropy tokens (sessions) are stored as a plain SHA-256 digest.
* Low-entropy codes (login codes, handover codes) are stored as a keyed HMAC,
  so a database leak alone cannot be brute-forced back to the code.
* Passwords use Argon2id (blueprint H.2): staff passwords, and since D-119
  every account's email-and-password sign-in, with the same hasher. One
  password is slow and needs much memory on purpose, so only
  `MARKX_PASSWORD_PLACES` are worked out at the same time in one process, and
  the others wait for their turn (`_place`, D-190). How a request waits before
  that, without holding anything, is in `markx.core.turns.queue`.
* Sensitive columns use Fernet with a key held outside the database.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
from collections.abc import Iterator
from contextlib import contextmanager

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet, InvalidToken

from markx.core.config import get_config
from markx.core.turns.busy import SignInBusy

# PROVISIONAL (P-190-1, D-190): the strongest in memory of the settings that OWASP's Password
# Storage Cheat Sheet names for Argon2id (looked up on 30 December 2026): 46 MiB, one pass, one
# lane. Until then it was 64 MiB, three passes, four lanes, which took three to four times as long:
# too long for a server with one processor when many people sign in in the same moment.
#   Measured with `scripts/measure_passwords.py`; THE FOUNDER MUST CONFIRM OR CHANGE IT BEFORE
#   MARKX GOES LIVE.
_password_hasher = PasswordHasher(time_cost=1, memory_cost=47_104, parallelism=1)
# What every password was kept with until D-190. It goes on working (the hash says itself how it was
# made) and is made anew at its owner's next right sign-in (`needs_renewal`).
_until_d190 = PasswordHasher(time_cost=3, memory_cost=65_536, parallelism=4)
# PROVISIONAL (P-190-3): how long a password waits for its turn, in the queue and here; as long as a
# picture does (P-133-3).
WAIT_SECONDS = 15.0

MIN_STAFF_PASSWORD_LENGTH = 12


def new_token() -> str:
    """A URL-safe random token with 256 bits of entropy."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def keyed_hash(purpose: str, *parts: str) -> bytes:
    """HMAC-SHA256 over the parts, domain-separated by purpose."""
    key = get_config().secret_key.encode()
    message = "\x1f".join((purpose, *parts)).encode()
    return hmac.new(key, message, hashlib.sha256).digest()


def sign(purpose: str, *parts: str, length: int = 22) -> str:
    """A short URL-safe signature. 22 base64 characters carry 132 bits."""
    digest = keyed_hash(purpose, *parts)
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")[:length]


def constant_time_equal(a: bytes | str, b: bytes | str) -> bool:
    a_bytes = a.encode() if isinstance(a, str) else a
    b_bytes = b.encode() if isinstance(b, str) else b
    return hmac.compare_digest(a_bytes, b_bytes)


def derive_numeric_code(purpose: str, *parts: str, digits: int = 6) -> str:
    """A decimal code derived from the server secret, so it never needs storing.

    Used for handover codes: the buyer's page can show the code again at any
    time, yet the database holds nothing that reveals it.
    """
    digest = keyed_hash(purpose, *parts)
    return f"{int.from_bytes(digest[:8], 'big') % 10**digits:0{digits}d}"


_places: threading.BoundedSemaphore | None = None
_first = threading.Lock()


def places() -> threading.BoundedSemaphore:
    """This process's places to work out a password. Made when the first is asked for: a part of
    MarkX that works none out, as the backup, never reads the settings because of it."""
    global _places
    if _places is None:
        with _first:
            if _places is None:
                _places = threading.BoundedSemaphore(get_config().password_places)
    return _places


@contextmanager
def _place() -> Iterator[None]:
    """One of this process's places to work out a password."""
    if not places().acquire(timeout=WAIT_SECONDS):
        raise SignInBusy
    try:
        yield
    finally:
        places().release()


def hash_password(password: str, *, min_length: int = MIN_STAFF_PASSWORD_LENGTH) -> str:
    """Argon2id. Staff passwords keep their minimum; an account's own
    password (D-119) passes the setting `auth.password_min_length`."""
    if len(password) < min_length:
        raise ValueError(f"password must have at least {min_length} characters")
    with _place():
        return _password_hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    with _place():
        try:
            return _password_hasher.verify(password_hash, password)
        except VerificationError:
            _the_other_run(password_hash, password)
        except InvalidHashError:
            # Nothing was worked out yet.
            _until_d190.hash(password)
            _password_hasher.hash(password)
        return False


def _the_other_run(password_hash: str, password: str) -> None:
    """Every wrong password takes the same two runs, one as passwords are kept today and one as they
    were until D-190, whichever way the right one is kept and whether or not there is one. So the
    time of an answer says nothing (D-119), on one processor or on several. A right one is quick."""
    (_password_hasher if needs_renewal(password_hash) else _until_d190).hash(password)


def refused_all_the_same(password_hash: str, password: str) -> None:
    """The password was right and the answer is no, because of something else, in the words for a
    wrong one: the work that a wrong one takes beside."""
    with _place():
        _the_other_run(password_hash, password)


def needs_renewal(password_hash: str) -> bool:
    """Kept in another way than today. Its owner's next right sign-in makes it anew."""
    return _password_hasher.check_needs_rehash(password_hash)


_STAND_IN = _password_hasher.hash("timing-equaliser-not-a-real-password")


def verify_nobodys_password(password: str) -> None:
    """The work of a wrong password, for an address, a number or an account that is not there."""
    verify_password(_STAND_IN, password)


def _fernet() -> Fernet:
    return Fernet(get_config().encryption_key.encode())


def encrypt_text(plain: str) -> bytes:
    return _fernet().encrypt(plain.encode())


def decrypt_text(cipher: bytes) -> str:
    try:
        return _fernet().decrypt(bytes(cipher)).decode()
    except InvalidToken as exc:
        raise ValueError("stored value cannot be decrypted with the configured key") from exc
