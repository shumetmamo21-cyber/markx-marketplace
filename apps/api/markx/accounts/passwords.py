"""Signing in with an email address and a password (D-119).

The founder's decision of 9 December 2026: email and password become the
main way to sign in and to make an account, for buyers and sellers alike,
until a real domain allows email messages and Google sign-in. It replaces
"Telegram only" (decision SI-1, D-101); Telegram stays as the second way.
Staff keep their own, stronger sign-in, unchanged (`service.staff_step_up`
refuses a session signed in here).

**One account per person.** An email address is unique and compared in
lower case: it is stored that way, and the database refuses anything else.
A person who signs in with Telegram adds an email address and a password to
that same account (`add_email`), and a person with an email account
connects Telegram to it (`telegram_link`), never the other way round by
accident: an address another account has, or a Telegram account another
account has, is refused. Making a new account while signed in is refused.

**Passwords** are stored as staff passwords are: Argon2id
(`markx.core.security.hash_password`), with at least
`auth.password_min_length` characters (PROVISIONAL P-119-1).

**An address is "not yet confirmed"** (`users.email_confirmed_at` empty) until
the person opens the link MarkX emails to it, on a server that sends email
(D-122, `email_links`). With a confirmed address "Forgot password" works by
email. Whether or not the server sends email, it also works in two other
ways:

* *Through Telegram,* only for an account that a link by email cannot help:
  its address is not confirmed, or this server sends no email (the founder's
  rule, D-130; `email_can_reset`). For `TELEGRAM_PROOF_MINUTES` after a
  sign-in with the account's own Telegram account, that session may then
  choose a new password without the old one (`change_password`). Every other
  new password needs the old one, or a link by email (P-119-11).
* *Through MarkX staff*, only for an account with no Telegram (the founder's
  rules after the outside review of pull request #27, D2; rule 2a of D-101:
  a recycled phone number must never reach another person's account):
  - A phone number never proves who someone is: the staff tool neither
    shows it nor suggests it.
  - An account with a Telegram account, connected or remembered (D-101), is
    refused: that person recovers through Telegram themselves.
  - Staff check details from the account's own orders, an order code with
    one of its items and the day it was placed (`RecoveryCheck`); the tool
    says what to ask for, never the answers. An account with no orders
    cannot be recovered by staff.
  - The code works only after `auth.recovery_wait_hours` (P-119-19). The
    account shows a warning meanwhile, and the owner signing in cancels it
    (`recovery_codes`). When another member of staff could help, a second
    one must approve the code (P-119-21).
  - The person enters the code with their email address and a new password
    (`recover_with_code`); staff never see or choose the password. For
    `auth.recovery_telegram_block_days` (P-119-20) the account then
    connects no Telegram account.
  - Every step is in the audit log with the member of staff who took it;
    the not-your-own-shop rule applies to making and approving a code, and
    no code is ever made for a staff account.

**Safety.**

* The same answer, the same work (one Argon2id check) and the same counting
  for an unknown email address and a wrong password, so the answer never
  says whether an address has an account.
* Strangers stop only the place they try from (the outside review's D1, the
  lesson of M3). Wrong passwords pause one email address for the network
  address they came from (P-119-2, P-119-3) and for their network (P-119-13).
  Many wrong passwords from everywhere (P-119-4) only slow new tries down:
  one try per network every `auth.sign_in_slow_seconds` (P-119-14). Nothing
  ever locks the whole account.
* A browser that has signed in to the account before (`browsers`) is never
  locked out or slowed by other people's attempts: its own attempts are
  counted on their own, with the same limits.
* Every wrong try also counts per network address and per network (P-119-5,
  P-119-6), against guessing across many accounts; a known browser is again
  held only to its own. A right password counts nothing there: people who
  share an address take no room from each other by signing in (D-192). New
  accounts and recovery codes have a count of their own (P-192-1).
* A valid, unused recovery code always works, whatever the lock: it is
  checked before any limit. It has 16 digits (P-119-18), so guessing it is
  hopeless even unlimited, and wrong guesses never end it.
* The session is the same as every other customer session: an HttpOnly
  cookie, a fresh token at every sign-in, and the request-forgery checks
  every request that changes data already passes (`core/http.py`,
  `accounts/deps.py`).
* A real server allows all of this; no setting turns any other check off.
"""

from __future__ import annotations

import contextlib
import logging
import re
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, Text, and_, exists, func, literal, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession
from sqlalchemy.orm import aliased

from markx.accounts import browsers, recovery_codes, service
from markx.accounts.models import (
    EMAIL_MAX_LENGTH,
    TELEGRAM_PROVEN,
    AccountRecoveryCode,
    Session,
    SessionKind,
    SignInMethod,
    StaffMember,
    User,
    UserStatus,
)
from markx.accounts.permissions import STAFF_PERMISSIONS, StaffCapability
from markx.accounts.recovery_codes import RevokedReason
from markx.accounts.signed_in import after_sign_in, browser_attempts_bucket, remember_browser
from markx.audit import service as audit
from markx.audit.models import AuditLog
from markx.audit.service import Actor
from markx.core import ratelimit
from markx.core import settings_store as settings
from markx.core.botcheck import REGISTER_ACTION, get_bot_check
from markx.core.brand import BRAND
from markx.core.codes import new_numeric_code, order_codes_meant
from markx.core.config import get_config
from markx.core.db import let_go, session_scope
from markx.core.errors import (
    AppError,
    Conflict,
    NotFound,
    PermissionDenied,
    RateLimited,
    ValidationFailed,
)
from markx.core.ids import uuid7
from markx.core.security import (
    constant_time_equal,
    hash_password,
    keyed_hash,
    needs_renewal,
    refused_all_the_same,
    verify_nobodys_password,
    verify_password,
)
from markx.notifications import security
from markx.notifications import service as notifications
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import Order, OrderItem, SellerOrder
from markx.rules import service as rules
from markx.sellers.models import Seller, SellerMember
from markx.trust.conflict import refuse_conflict

logger = logging.getLogger("markx.accounts.passwords")

# Longer than any password a person types; Argon2id itself has no limit.
MAX_PASSWORD_LENGTH = 256
MAX_NAME_LENGTH = 100
# PROVISIONAL (P-119-18): a recovery code has sixteen digits, read out in
# four groups of four. A valid code always works, whatever the lock (the
# founder's rule after the review's D1), so a code must stay out of reach
# of guessing even without any limit: one in 10^16.
RECOVERY_CODE_DIGITS = 16
# Adding an email address or changing a password: tries one account may
# make in an hour.
CHANGES_PER_ACCOUNT_PER_HOUR = 10
# PROVISIONAL (P-119-11): how long a sign-in with Telegram proves who the
# person is, so that a new password needs no old one ("Forgot password"
# through Telegram). A session older than this needs the old password, or a
# new sign-in with Telegram.
TELEGRAM_PROOF_MINUTES = 30
_TELEGRAM_PROVEN_METHODS = frozenset(m.value for m in TELEGRAM_PROVEN)
# PROVISIONAL (P-130-2): connecting Telegram, or adding an email address and a
# password, needs a sign-in no older than this, or the account's password. The
# founder's own number for the important steps of D-190, and for how long one
# answer holds: `proved_recently`.
#   Named by the founder as provisional; THE FOUNDER MUST CONFIRM OR CHANGE IT
#   BEFORE MARKX GOES LIVE.
RECENT_SIGN_IN_MINUTES = 10
# The first key of the advisory lock taken for one email address. "MXEM".
_EMAIL_LOCK_SPACE = 0x4D58454D

# Lower case, ASCII, name@domain.tld: what people in Ethiopia use, and what
# the database's own check (`email_lower_case_format`) keeps.
_EMAIL = re.compile(
    r"[a-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[a-z0-9!#$%&'*+/=?^_`{|}~-]+)*"
    r"@(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]"
)
_CODE_SEPARATORS = re.compile(r"[\s-]+")

# Passwords too easy to guess, refused whatever their length. Compared in
# lower case. A short list on purpose: the minimum length does the rest.
_TOO_EASY = frozenset(
    {
        "password", "password1", "password12", "password123", "password1234", "passw0rd",
        "12345678", "123456789", "1234567890", "0123456789", "0987654321", "987654321",
        "11111111", "1111111111", "00000000", "0000000000", "12341234", "123123123",
        "qwertyuiop", "qwerty123", "qwerty1234", "1q2w3e4r", "1q2w3e4r5t", "asdfghjkl",
        "iloveyou", "abcd1234", "abc12345", "abcdefgh", "abcdefghij", "letmein123",
        "welcome123", "markx123", "markx2026", "markx12345", "ethiopia", "ethiopia1",
        "ethiopia123", "addisababa", "addis1234",
    }
)  # fmt: skip


def _now() -> datetime:
    return datetime.now(UTC)


def email_goes_out(db: DbSession) -> bool:
    """Whether this server sends email at all."""
    return get_config().email_on and settings.get_int(db, "email.daily_total") > 0


def email_can_reset(db: DbSession, user: User) -> bool:
    """Whether "Forgot password?" by email works for this account: this server
    sends email, its owner has confirmed the address (P-122-6), and it is no
    staff account, which no link by email ever opens (P-119-10)."""
    return (
        email_goes_out(db)
        and user.email_confirmed_at is not None
        and service.active_staff_for(db, user.id) is None
    )


def needs_current_password(
    db: DbSession,
    user: User,
    method: str | None,
    signed_in_at: datetime | None,
    *,
    now: datetime | None = None,
) -> bool:
    """Whether a new password needs the current one in a session signed in
    with `method` at `signed_in_at` (None: just now). Always where a link by
    email can choose a new one instead (D-130); otherwise not within
    `TELEGRAM_PROOF_MINUTES` of a sign-in with Telegram (D-119, P-119-11)."""
    if method not in _TELEGRAM_PROVEN_METHODS or email_can_reset(db, user):
        return True
    moment = now or _now()
    return (signed_in_at or moment) < moment - timedelta(minutes=TELEGRAM_PROOF_MINUTES)


# -- checks ------------------------------------------------------------------------------


def parse_email(raw: str) -> str:
    """The address as stored: trimmed and lower case. Refused if it is not
    one, with the same words whatever is wrong with it."""
    email = raw.strip().lower()
    local = email.split("@", 1)[0]
    if len(email) > EMAIL_MAX_LENGTH or len(local) > 64 or not _EMAIL.fullmatch(email):
        raise _not_an_email()
    return email


def _parse_new_email(raw: str) -> str:
    """An address for a new account, or one being added to an account: as
    `parse_email`. A server that sends email (D-122) takes no name with "=?" in
    it either: in an email that means "encoded text follows" (RFC 2047), so
    none can be addressed to it. While email is off every address is taken as
    before, and an account that has such an address signs in with it."""
    email = parse_email(raw)
    if get_config().email_on and "=?" in email.split("@", 1)[0]:
        raise _not_an_email()
    return email


def _not_an_email() -> ValidationFailed:
    return ValidationFailed("email_invalid", "Enter an email address, such as name@example.com.")


def mask_email(email: str) -> str:
    """For the audit log and staff screens that need no more: a…@example.com."""
    local, _, domain = email.partition("@")
    return f"{local[:1]}…@{domain}"


def _clean_name(raw: str) -> str:
    name = " ".join(raw.split())
    if not name or len(name) > MAX_NAME_LENGTH:
        raise ValidationFailed("name_required", "Enter your name.")
    return name


def _check_new_password(db: DbSession, password: str, email: str) -> int:
    """Check a new password's rules, without hashing it. Returns the minimum
    length in force."""
    minimum = settings.get_int(db, "auth.password_min_length")
    if len(password) < minimum:
        raise ValidationFailed(
            "password_too_short",
            f"Use at least {minimum} characters for your password.",
            details={"min_length": minimum},
        )
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ValidationFailed(
            "password_too_long", f"Use at most {MAX_PASSWORD_LENGTH} characters."
        )
    folded = password.strip().lower()
    local = email.split("@", 1)[0]
    if len(set(password)) < 3 or folded in _TOO_EASY or folded in (email, local):
        raise ValidationFailed(
            "password_too_easy", "That password is too easy to guess. Choose another one."
        )
    return minimum


def _new_password_hash(db: DbSession, password: str, email: str) -> str:
    """Check a new password and return its Argon2id hash."""
    minimum = _check_new_password(db, password, email)
    return hash_password(password, min_length=minimum)


# -- limits (the lesson of M3: strangers stop only the place they try from) ----------------


def _email_ref(email: str) -> str:
    """The address in a rate-limit bucket's name: a keyed hash, never the address."""
    return keyed_hash("account-email", email).hex()[:32]


def _known(
    db: DbSession, user: User | None, browser_token: str | None, now: datetime
) -> str | None:
    """The browser's reference when it has signed in to `user` before, else
    None. The same query runs for an unknown address."""
    if browser_token is None:
        return None
    known = browsers.is_known(db, user.id if user is not None else None, browser_token, now)
    return browsers.reference(browser_token) if known else None


def _attempts_paused(exc: RateLimited) -> RateLimited:
    return RateLimited(
        "password_attempts_paused",
        "Too many tries from here. Please wait and try again.",
        details=exc.details,
    )


_HOUR = timedelta(hours=1)
# Whose hourly room of an address and of its network a try takes (D-192): signing in has one, and
# new accounts and recovery codes have their own, with the same numbers (PROVISIONAL P-192-1).
_SIGNING_IN = "password"
_MAKING_OR_RECOVERING = "account"


def _rooms(db: DbSession, ip: str | None, whose: str) -> list[tuple[str, int]]:
    """The hourly room of one address and of its network (P-119-5, P-119-6)."""
    return [
        (
            f"{whose}:ip:{ip or 'unknown'}",
            settings.get_int(db, "auth.password_attempts_per_ip_per_hour"),
        ),
        (
            f"{whose}:net:{service._network_of(ip)}",
            settings.get_int(db, "auth.password_attempts_per_network_per_hour"),
        ),
    ]


def _count_browser(db: DbSession, known: str | None) -> None:
    """A browser known to the account is held to its own tries alone, right or wrong: other
    people's, from a shared address, never lock it out (D-119, review D1)."""
    if known is None:
        return
    try:
        ratelimit.hit(
            browser_attempts_bucket(known),
            settings.get_int(db, "auth.password_attempts_per_ip_per_hour"),
            _HOUR,
        )
    except RateLimited as exc:
        raise _attempts_paused(exc) from exc


def _count_attempt(
    db: DbSession, ip: str | None, known: str | None = None, *, whose: str = _SIGNING_IN
) -> None:
    """One try more from this address and its network. A known browser's counts there too, but
    never stops it."""
    for bucket, limit in _rooms(db, ip, whose):
        try:
            ratelimit.hit(bucket, limit, _HOUR)
        except RateLimited as exc:
            if known is None:
                raise _attempts_paused(exc) from exc


def _refuse_without_room(db: DbSession, ip: str | None, known: str | None) -> None:
    """Too many wrong passwords came from this address or its network in this hour. Only looks: a
    right password uses nothing up (D-192), so a try is counted once it is known to be wrong."""
    if known is not None:
        return
    for bucket, limit in _rooms(db, ip, _SIGNING_IN):
        if ratelimit.current(bucket, _HOUR) >= limit:
            raise _attempts_paused(
                RateLimited(
                    "rate_limited",
                    "Too many requests. Please wait and try again.",
                    details={"retry_after_seconds": ratelimit.seconds_left(_HOUR)},
                )
            )


def _pause(db: DbSession) -> timedelta:
    return timedelta(minutes=settings.get_int(db, "auth.password_pause_minutes"))


def _failure_buckets(
    db: DbSession, email: str, ip: str | None, known: str | None
) -> list[tuple[str, int, timedelta]]:
    """The places wrong passwords for one address pause: the network address
    they came from (P-119-2) and its network (P-119-13), for P-119-3; or, for
    a browser that has signed in to the account before, that browser alone."""
    ref = _email_ref(email)
    before_pause = settings.get_int(db, "auth.password_failures_before_pause")
    if known is not None:
        return [(f"password:fail:{ref}:browser:{known}", before_pause, _pause(db))]
    return [
        (f"password:fail:{ref}:{ip or 'unknown'}", before_pause, _pause(db)),
        (
            f"password:fail:{ref}:net:{service._network_of(ip)}",
            settings.get_int(db, "auth.password_failures_per_network"),
            _pause(db),
        ),
    ]


def _account_failures(db: DbSession, email: str) -> tuple[str, int, timedelta]:
    """Wrong passwords for one address from everywhere in an hour (P-119-4):
    they slow new tries down, never lock anyone out."""
    return (
        f"password:fail:{_email_ref(email)}",
        settings.get_int(db, "auth.password_failures_per_account_per_hour"),
        timedelta(hours=1),
    )


def _refuse_while_paused(
    db: DbSession, email: str, ip: str | None, known: str | None, now: datetime
) -> None:
    for bucket, limit, window in _failure_buckets(db, email, ip, known):
        if ratelimit.current(bucket, window, now=now) >= limit:
            raise RateLimited(
                "password_sign_in_paused",
                "Too many wrong tries for this email address from here. Wait a few minutes.",
                details={"retry_after_seconds": ratelimit.seconds_left(window, now=now)},
            )


def _slow_down(db: DbSession, email: str, ip: str | None, known: str | None, now: datetime) -> None:
    """While many wrong passwords are tried for one address from everywhere,
    each network may try it once every `auth.sign_in_slow_seconds` (P-119-14).
    A browser that has signed in to the account before is never slowed."""
    if known is not None:
        return
    bucket, limit, window = _account_failures(db, email)
    if ratelimit.current(bucket, window, now=now) < limit:
        return
    seconds = settings.get_int(db, "auth.sign_in_slow_seconds")
    try:
        ratelimit.hit(
            f"password:slow:{_email_ref(email)}:{service._network_of(ip)}",
            1,
            timedelta(seconds=seconds),
            now=now,
        )
    except RateLimited as exc:
        raise RateLimited(
            "password_sign_in_slowed",
            "Many wrong passwords were tried for this email address. Please wait a minute, "
            "then try again.",
            details=exc.details,
        ) from exc


def _count_failure(
    db: DbSession, email: str, ip: str | None, known: str | None, now: datetime
) -> None:
    for bucket, limit, window in [
        *_failure_buckets(db, email, ip, known),
        _account_failures(db, email),
    ]:
        # The count is what matters; this answer stays "not right".
        with contextlib.suppress(RateLimited):
            ratelimit.hit(bucket, limit, window, now=now)


def _wrong(db: DbSession, email: str, ip: str | None, known: str | None, now: datetime) -> AppError:
    """The answer to a wrong password, counted now that it is known to be wrong. Of tries that came
    in the same moment only as many are answered as the hour had room for: whoever is beyond that
    learns nothing about the password (D-192)."""
    _count_failure(db, email, ip, known, now)
    try:
        _count_attempt(db, ip, known)
    except RateLimited as exc:
        return exc
    return _not_right()


def _not_right() -> AppError:
    # One answer for an unknown address and a wrong password (D-119).
    return AppError(
        "email_password_invalid",
        "That email address or password is not right.",
        status_code=401,
    )


def _parse_counted(
    db: DbSession, raw_email: str, ip: str | None, *, whose: str = _SIGNING_IN
) -> str:
    """The address; a malformed one still counts as a wrong try from here."""
    try:
        return parse_email(raw_email)
    except ValidationFailed:
        _count_attempt(db, ip, whose=whose)
        raise


def _lock_email(db: DbSession, email: str) -> None:
    """Two requests for one address at once wait for each other."""
    db.execute(
        select(
            func.pg_advisory_xact_lock(_EMAIL_LOCK_SPACE, func.hashtext(literal(email, type_=Text)))
        )
    )


def _lock_user(db: DbSession, user_id: uuid.UUID, *, new_address: bool = False) -> User:
    """The account's row, always before its links, codes and sessions.
    FOR NO KEY UPDATE (D-027): rows that only refer to the account can still be
    written meanwhile, so staff who stop a code and tell its owner never wait
    for a link that is waiting for that code (D-122). `new_address`: the
    address is a key, so changing it needs the whole row from the start."""
    user = db.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update(key_share=not new_address)
        .execution_options(populate_existing=True)
    )
    if user is None:
        raise NotFound("account_not_found", "That account was not found.")
    return user


def _require_customer_session(session: Session) -> None:
    if session.kind != SessionKind.CUSTOMER:
        # Staff powers and personal settings never mix in one session (C.1).
        raise PermissionDenied(
            "customer_session_required", "Sign in to your own account to change this."
        )


def signed_in_recently(signed_in_at: datetime | None, now: datetime) -> bool:
    """`None`: signed in by this very request."""
    return signed_in_at is None or signed_in_at >= now - timedelta(minutes=RECENT_SIGN_IN_MINUTES)


def proved_recently(session: Session, now: datetime) -> bool:
    """Whether whoever holds this session has shown a short while ago who they are: they signed in,
    or gave the password for an important step. Then the next steps ask for nothing (D-190)."""
    return signed_in_recently(session.created_at, now) or (
        session.proved_at is not None and signed_in_recently(session.proved_at, now)
    )


def proof_needed(user: User, signed_in_at: datetime | None, now: datetime) -> str:
    """What this session needs before it connects Telegram or adds an email
    address (D-130): "none", the account's "password", or a new "sign_in"
    where the account has no password. Asked anew each time: a new way into the
    account is not one of several steps in a row."""
    if signed_in_recently(signed_in_at, now):
        return "none"
    return "password" if user.password_hash is not None else "sign_in"


def step_proof_needed(user: User, session: Session | None, now: datetime) -> str:
    """The same before an important step (D-133, D-190), for which one answer holds a while.
    `session` is None: signed in by this very request."""
    if session is None or proved_recently(session, now):
        return "none"
    return proof_needed(user, session.created_at, now)


def _refuse(needed: str) -> None:
    if needed == "sign_in":
        raise PermissionDenied(
            "recent_sign_in_required",
            "You signed in a while ago. Sign in again, then do this within "
            f"{RECENT_SIGN_IN_MINUTES} minutes.",
        )
    if needed == "password":
        raise ValidationFailed(
            "account_password_required", f"Enter the password of your {BRAND} account."
        )


def refuse_unproved(user: User, session: Session, now: datetime) -> None:
    """An important step in a session that has not shown lately who holds it (D-190). The page then
    asks in the same place, sends the password to `POST /me/prove`, and does the step again."""
    _refuse(step_proof_needed(user, session, now))


def _give_password(
    db: DbSession, user: User, session: Session, password: str | None, needed: str, now: datetime
) -> bool:
    """The password where it is needed, else what is needed instead. Returns whether it was given."""
    if not password or needed != "password":
        _refuse(needed)
        return False
    # Counted before it is looked at, with the tries to change it (D-128).
    ratelimit.hit(
        f"password:change:user:{user.id}", CHANGES_PER_ACCOUNT_PER_HOUR, timedelta(hours=1)
    )
    prove_current_password(db, user, session, password, now=now)
    return True


def prove_it_is_you(
    db: DbSession, user: User, session: Session, *, password: str | None, now: datetime
) -> None:
    """Whoever holds a phone that is signed in is not always its owner. A new
    way into the account needs the account's password, or a sign-in of the
    last `RECENT_SIGN_IN_MINUTES` (D-130). The caller holds the account's row."""
    _give_password(db, user, session, password, proof_needed(user, session.created_at, now), now)


def prove(db: DbSession, user_id: uuid.UUID, session: Session, *, password: str | None) -> None:
    """The proof before an important step (D-133, D-190), for the whole session: what comes in the
    next `RECENT_SIGN_IN_MINUTES` asks for nothing. Before the caller locks a shop, so that nobody
    else waits for a password. Kept at once, whatever becomes of the step."""
    _require_customer_session(session)
    user, now = _lock_user(db, user_id), _now()
    # A password that comes along is looked at, also while an earlier answer still holds.
    needed = (
        proof_needed(user, session.created_at, now)
        if password
        else step_proof_needed(user, session, now)
    )
    if _give_password(db, user, session, password, needed, now):
        session.proved_at = now
    db.commit()


def _had_other_sessions(db: DbSession, user_id: uuid.UUID, now: datetime) -> bool:
    return (
        db.scalar(
            select(Session.id)
            .where(
                Session.user_id == user_id, Session.revoked_at.is_(None), Session.expires_at > now
            )
            .limit(1)
        )
        is not None
    )


def _end_other_sessions(
    db: DbSession, user_id: uuid.UUID, keep: uuid.UUID | None, now: datetime
) -> None:
    condition = [Session.user_id == user_id, Session.revoked_at.is_(None)]
    if keep is not None:
        condition.append(Session.id != keep)
    db.execute(update(Session).where(*condition).values(revoked_at=now))


# -- making an account and signing in -----------------------------------------------------


def register(
    db: DbSession,
    *,
    name: str,
    raw_email: str,
    password: str,
    language: str,
    ip: str | None,
    user_agent: str | None,
    bot_token: str | None,
    signed_in: bool,
    browser_token: str | None = None,
    rules_seen: dict[str, int] | None = None,
) -> tuple[User, str]:
    """A new account with a name, an email address and a password, signed in
    at once. The address is not yet confirmed (`email_links`, D-122)."""
    if signed_in:
        # One person, one account: someone signed in adds an email address
        # to the account they have.
        raise Conflict(
            "already_signed_in",
            "You are already signed in. Add an email address and a password to this account "
            "on your account page instead.",
        )
    # A robot that fails the check counts against nobody's limits.
    if not get_bot_check(REGISTER_ACTION).verify(bot_token, ip):
        raise PermissionDenied("bot_check_failed", "We could not confirm you are a person.")
    _count_attempt(db, ip, whose=_MAKING_OR_RECOVERING)
    try:
        ratelimit.hit(
            f"register:ip:{ip or 'unknown'}",
            settings.get_int(db, "auth.registrations_per_ip_per_hour"),
            timedelta(hours=1),
        )
    except RateLimited as exc:
        raise RateLimited(
            "registrations_paused",
            "Too many new accounts from here. Please try again later.",
            details=exc.details,
        ) from exc
    email = _parse_new_email(raw_email)
    cleaned = _clean_name(name)
    minimum = _check_new_password(db, password, email)
    let_go(db)
    password_hash = hash_password(password, min_length=minimum)
    _lock_email(db, email)
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        # A new account is signed in at once, so it cannot be made without
        # saying this (PROVISIONAL P-119-9; D-122 leaves it so); the limits
        # above slow anyone who tries many addresses.
        raise Conflict(
            "email_in_use",
            "An account with this email address already exists. Sign in, or use “Forgot password”.",
        )
    now = _now()
    user = User(
        id=uuid7(),
        email=email,
        password_hash=password_hash,
        password_changed_at=now,
        name=cleaned,
        language=language,
    )
    try:
        with db.begin_nested():
            db.add(user)
            db.flush()
    except IntegrityError:
        raise Conflict(
            "email_in_use", "An account with this email address already exists."
        ) from None
    actor = Actor(type="user", user_id=user.id, ip=ip)
    audit.record_by(
        db, actor, "account.created", "user", user.id,
        after={"method": "email", "email": mask_email(email)},
    )  # fmt: skip
    rules.registered(db, user, rules_seen)
    token = service.start_session(
        db, user, kind=SessionKind.CUSTOMER, transport="cookie", ip=ip, user_agent=user_agent,
        method=SignInMethod.PASSWORD,
    )  # fmt: skip
    after_sign_in(db, user, browser_token=browser_token, now=now, actor=actor, is_new_account=True)
    return user, token


def sign_in(
    db: DbSession,
    *,
    raw_email: str,
    password: str,
    ip: str | None,
    user_agent: str | None,
    previous_session_token: str | None,
    browser_token: str | None = None,
    caller_holds_a_row: bool = False,
) -> tuple[User, str]:
    """Email address and password. A wrong password and an unknown address
    get the same answer after the same work, and count the same. Wrong
    tries stop only the place they come from; a browser that has signed in
    to the account before is held only to its own (D-119, review D1). A right
    password takes no room from anybody at its address (D-192)."""
    email = _parse_counted(db, raw_email, ip)
    now = _now()
    user = db.scalar(select(User).where(User.email == email))
    known = _known(db, user, browser_token, now)
    _count_browser(db, known)
    _refuse_without_room(db, ip, known)
    _refuse_while_paused(db, email, ip, known, now)
    _slow_down(db, email, ip, known, now)
    # Whoever waits for their turn keeps no connection to the database (D-190).
    if not caller_holds_a_row:
        let_go(db)
    if user is None or user.password_hash is None:
        verify_nobodys_password(password)
        raise _wrong(db, email, ip, known, now)
    checked, chosen_at = user.password_hash, user.password_changed_at
    if not verify_password(checked, password):
        raise _wrong(db, email, ip, known, now)
    try:
        _refuse_without_room(db, ip, known)
    except RateLimited:
        # The last room went to wrong ones that came in this same moment. In as long as they take.
        refused_all_the_same(checked, password)
        raise
    if not caller_holds_a_row:
        let_go(db)
    # Kept as before D-190: made anew now that it is known and right.
    renewed = hash_password(password, min_length=0) if needs_renewal(checked) else None
    # Checking takes a moment, in which the person may have chosen a new
    # password: every session ended then, and the old password must not
    # start another one (D-122).
    user = _lock_user(db, user.id)
    if user.password_hash == checked:
        user.password_hash = renewed or checked
    elif renewed is None or user.password_changed_at != chosen_at:
        # Not only made anew by the same person signing in twice in this moment.
        raise _wrong(db, email, ip, known, now)
    if user.status != UserStatus.ACTIVE:
        raise PermissionDenied("account_blocked", "This account cannot sign in.")
    # A new session at every sign-in (blueprint F.4): the old one is retired.
    if previous_session_token:
        service.end_session_by_token(db, previous_session_token)
    signed_in_elsewhere = _had_other_sessions(db, user.id, now)
    token = service.start_session(
        db, user, kind=SessionKind.CUSTOMER, transport="cookie", ip=ip, user_agent=user_agent,
        method=SignInMethod.PASSWORD,
    )  # fmt: skip
    actor = Actor(type="user", user_id=user.id, ip=ip)
    audit.record_by(db, actor, "auth.password_sign_in", "user", user.id)
    after_sign_in(
        db, user, browser_token=browser_token, now=now, actor=actor,
        signed_in_elsewhere=signed_in_elsewhere,
    )  # fmt: skip
    return user, token


# -- the signed-in person's own account ----------------------------------------------------


def add_email(
    db: DbSession, user: User, session: Session, *, raw_email: str, password: str, actor: Actor
) -> User:
    """Someone who signs in with Telegram (or an SMS code) adds an email
    address and a password to the same account (D-119). An address that
    belongs to another account is refused: one person, one account. It needs a
    sign-in of the last ten minutes: the account has no password yet that
    could prove who asks (D-130)."""
    _require_customer_session(session)
    if user.email is None:
        prove_it_is_you(db, user, session, password=None, now=_now())
    ratelimit.hit(
        f"password:change:user:{user.id}", CHANGES_PER_ACCOUNT_PER_HOUR, timedelta(hours=1)
    )
    email = _parse_new_email(raw_email)
    minimum = _check_new_password(db, password, email)
    let_go(db)
    password_hash = hash_password(password, min_length=minimum)
    _lock_email(db, email)
    user = _lock_user(db, user.id, new_address=True)
    if user.email is not None:
        raise Conflict(
            "email_already_added",
            "This account already has an email address. Change its password instead.",
        )
    if db.scalar(select(User.id).where(User.email == email, User.id != user.id)) is not None:
        raise Conflict(
            "email_in_use",
            f"This email address belongs to another {BRAND} account. Use another address, or "
            "sign in to that account with it.",
        )
    now = _now()
    try:
        with db.begin_nested():
            user.email = email
            user.password_hash = password_hash
            user.password_changed_at = now
            db.flush()
    except IntegrityError:
        db.refresh(user)
        raise Conflict(
            "email_in_use", f"This email address belongs to another {BRAND} account."
        ) from None
    audit.record_by(
        db, actor, "account.email_added", "user", user.id, after={"email": mask_email(email)}
    )
    security.tell(db, user, security.EMAIL_ADDED)
    return user


def sign_out_everywhere(db: DbSession, user_id: uuid.UUID) -> None:
    """Every session ends, and with them any link to choose a new password
    that MarkX emailed: whoever has one open elsewhere is out as well (D-122). So is every page that
    is still open inside Telegram (D-202); before the account, as everywhere."""
    # Imported here: signing in inside Telegram builds on this module.
    from markx.inside import service as inside

    inside.end_visits(db, db.scalar(select(User.bound_telegram_id).where(User.id == user_id)))
    _lock_user(db, user_id)
    service.end_all_sessions(db, user_id)
    recovery_codes.revoke_reset_links(db, user_id, _now())


def prove_current_password(
    db: DbSession, user: User, session: Session, password: str, *, now: datetime
) -> None:
    """Whoever is signed in types the account's password once more. Wrong ones
    pause this session only, never the account (review D1). The caller holds
    the account's row, so the password cannot change meanwhile."""
    if user.password_hash is None:  # whoever came with Google (D-205)
        raise Conflict("no_password_yet", "Add an email address and a password first.")
    bucket = f"password:current:{session.id}"
    limit = settings.get_int(db, "auth.password_failures_before_pause")
    if ratelimit.current(bucket, _pause(db), now=now) >= limit:
        raise RateLimited(
            "current_password_paused",
            "Too many wrong tries. Wait a few minutes, then try again.",
            details={"retry_after_seconds": ratelimit.seconds_left(_pause(db), now=now)},
        )
    if not verify_password(user.password_hash, password):
        with contextlib.suppress(RateLimited):
            ratelimit.hit(bucket, limit, _pause(db), now=now)
        raise AppError(
            "current_password_wrong", "Your current password is not right.", status_code=400
        )


def change_password(
    db: DbSession,
    user: User,
    session: Session,
    *,
    current_password: str | None,
    new_password: str,
    actor: Actor,
) -> User:
    """A new password. The current one is needed (D-130), unless "Forgot
    password?" by email cannot help this account and this session was signed
    in with the account's own Telegram account in the last
    `TELEGRAM_PROOF_MINUTES`, which has just proved who the person is: that is
    "Forgot password" through Telegram (D-119, P-119-11). Wrong current
    passwords pause this session only, never the account (review D1). Every
    other session of the account ends."""
    _require_customer_session(session)
    ratelimit.hit(
        f"password:change:user:{user.id}", CHANGES_PER_ACCOUNT_PER_HOUR, timedelta(hours=1)
    )
    user = _lock_user(db, user.id)
    if user.email is None or user.password_hash is None:
        raise Conflict("no_password_yet", "Add an email address and a password first.")
    now = _now()
    proven = not needs_current_password(
        db, user, session.sign_in_method, session.created_at, now=now
    )
    if not proven:
        if not current_password:
            raise ValidationFailed(
                "current_password_required",
                "Enter your current password. If you forgot it, see “Forgot password?”.",
            )
        prove_current_password(db, user, session, current_password, now=now)
    user.password_hash = _new_password_hash(db, new_password, user.email)
    user.password_changed_at = now
    _end_other_sessions(db, user.id, session.id, now)
    recovery_codes.revoke_open(db, user.id, now, RevokedReason.PASSWORD_CHANGED)
    recovery_codes.revoke_reset_links(db, user.id, now)
    if not proven:
        # Whoever asked staff to take the Telegram account off may be the one that
        # this shuts out (D-135). Not for a password chosen with Telegram alone.
        recovery_codes.end_removal_for_staff(db, user.id, now, actor, "new_password")
    db.flush()
    audit.record_by(
        db, actor, "account.password_changed", "user", user.id,
        after={"confirmed_by": "telegram" if proven else "current_password"},
    )  # fmt: skip
    security.tell(db, user, security.PASSWORD_CHANGED)
    return user


# -- recovery through MarkX staff (the founder's rules after the review's D2) -------------

# PROVISIONAL (P-119-22): the day an order was placed may be told one day
# off (Ethiopian time), and an item is named by words of at least three
# letters that are all whole words of its name (Amharic or English, with
# its variant).
CHECK_DAYS_OFF = 1
_MIN_WORD = 3
_WORD = re.compile(r"\w+")
# Wrong checks shown to staff: those of the last week.
WRONG_CHECKS_SHOWN = timedelta(days=7)
_CHECK_FAILED = "account.recovery_check_failed"


def _code_hash(code_id: uuid.UUID, code: str) -> bytes:
    return keyed_hash("account-recovery", str(code_id), code)


@dataclass(frozen=True, slots=True)
class RecoveryRequest:
    """A code staff made for an account, as staff see it: never the code."""

    code_id: uuid.UUID
    requested_at: datetime
    usable_from: datetime
    expires_at: datetime
    needs_approval: bool
    approved: bool


@dataclass(frozen=True, slots=True)
class FoundAccount:
    """What a member of staff sees to help: what to ask for, never the
    answers, and never the phone number, which proves nothing (D2)."""

    user_id: uuid.UUID
    name: str | None
    email: str
    telegram_connected: bool
    created_at: datetime
    shops: list[str]
    is_staff: bool
    open_code_expires_at: datetime | None
    # Why staff cannot make a code, or None when they may (after a check).
    refusal: str | None
    request: RecoveryRequest | None
    # Checks that did not match, in the last `WRONG_CHECKS_SHOWN`.
    wrong_checks: int


@dataclass(frozen=True, slots=True)
class RecoveryCheck:
    """What the person told staff about one of their orders."""

    order_code: str
    item: str
    ordered_on: date


def _shops_of(db: DbSession, user_id: uuid.UUID) -> list[tuple[uuid.UUID, str]]:
    rows = db.execute(
        select(Seller.id, Seller.trade_name)
        .join(SellerMember, SellerMember.seller_id == Seller.id)
        .where(SellerMember.user_id == user_id, SellerMember.is_active)
        .order_by(Seller.trade_name)
    ).all()
    return [(row.id, row.trade_name) for row in rows]


def _has_orders(db: DbSession, user_id: uuid.UUID) -> bool:
    return db.scalar(select(exists().where(Order.buyer_user_id == user_id))) is True


def _refusal(db: DbSession, user: User) -> AppError | None:
    """Why no code may be made for this account, before any check."""
    if service.active_staff_for(db, user.id) is not None:
        # A staff member's own account is never opened with a code another
        # member of staff made (PROVISIONAL P-119-10).
        return PermissionDenied(
            "staff_account_not_recoverable",
            f"This account belongs to a member of {BRAND} staff. It cannot be recovered with a code.",
        )
    if user.status != UserStatus.ACTIVE:
        return PermissionDenied("account_blocked", "This account cannot sign in.")
    if user.telegram_id is not None or user.bound_telegram_id is not None:
        # Connected, or remembered after "Disconnect Telegram" (D-101): only
        # that Telegram account can sign in, so its owner recovers alone.
        return Conflict(
            "recovery_through_telegram",
            "This account has a Telegram account. The person recovers it themselves: "
            "“Continue with Telegram”. Staff make no code for it.",
        )
    if not _has_orders(db, user.id):
        return Conflict(
            "recovery_no_history",
            "This account has no orders, so there is nothing only its owner would know. "
            "Staff cannot recover it.",
        )
    return None


def _usable(row: AccountRecoveryCode, now: datetime) -> bool:
    return (
        row.used_at is None
        and row.revoked_at is None
        and row.usable_from <= now < row.expires_at
        and (not row.needs_approval or row.approved_at is not None)
    )


def _request_of(row: AccountRecoveryCode | None, now: datetime) -> RecoveryRequest | None:
    if row is None or row.expires_at <= now:
        return None
    return RecoveryRequest(
        code_id=row.id,
        requested_at=row.created_at,
        usable_from=row.usable_from,
        expires_at=row.expires_at,
        needs_approval=row.needs_approval,
        approved=row.approved_at is not None,
    )


def _wrong_checks(db: DbSession, user_id: uuid.UUID, now: datetime) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.action == _CHECK_FAILED,
                AuditLog.target_type == "user",
                AuditLog.target_id == str(user_id),
                AuditLog.occurred_at > now - WRONG_CHECKS_SHOWN,
            )
        )
        or 0
    )


def find_account(db: DbSession, actor: Actor, *, raw_email: str) -> FoundAccount:
    """The account with an email address, for the recovery tool. The look-up
    is written to the audit log."""
    email = parse_email(raw_email)
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        raise NotFound("account_not_found", "No account has this email address.")
    now = _now()
    open_row = recovery_codes.open_code(db, user.id)
    request = _request_of(open_row, now)
    audit.record_by(db, actor, "account.recovery_lookup", "user", user.id)
    refusal = _refusal(db, user)
    return FoundAccount(
        user_id=user.id,
        name=user.name,
        email=email,
        telegram_connected=user.telegram_id is not None,
        created_at=user.created_at,
        shops=[name for _, name in _shops_of(db, user.id)],
        is_staff=service.active_staff_for(db, user.id) is not None,
        open_code_expires_at=request.expires_at if request is not None else None,
        refusal=refusal.code if refusal is not None else None,
        request=request,
        wrong_checks=_wrong_checks(db, user.id, now),
    )


def _words(text: str) -> list[str]:
    folded = unicodedata.normalize("NFKC", text).casefold()
    return [word for word in _WORD.findall(folded) if len(word) >= _MIN_WORD]


def _names_an_item(said: str, names: list[str]) -> bool:
    """Every word of at least three letters the person said is a whole word
    of the name of one item of the order (Amharic or English, with its
    variant): "Galaxy A16" names "Samsung Galaxy A16 128 GB"; "Sam" does not."""
    wanted = set(_words(said))
    return bool(wanted) and any(wanted <= set(_words(name)) for name in names)


def _matching_order(db: DbSession, user_id: uuid.UUID, check: RecoveryCheck) -> Order | None:
    # Whoever leaves out the first two letters may mean an order from before a change of the name.
    orders = db.scalars(
        select(Order).where(
            Order.code.in_(order_codes_meant(check.order_code)), Order.buyer_user_id == user_id
        )
    )
    order = next(
        (
            one
            for one in orders
            if abs((one.created_at.astimezone(ADDIS_ABABA).date() - check.ordered_on).days)
            <= CHECK_DAYS_OFF
        ),
        None,
    )
    if order is None:
        return None
    rows = db.execute(
        select(
            OrderItem.title_en, OrderItem.title_am, OrderItem.variant_label_en,
            OrderItem.variant_label_am,
        )
        .join(SellerOrder, SellerOrder.id == OrderItem.seller_order_id)
        .where(SellerOrder.order_id == order.id)
    ).all()  # fmt: skip
    names = [f"{row.title_en} {row.variant_label_en}" for row in rows] + [
        f"{row.title_am} {row.variant_label_am}" for row in rows
    ]
    return order if _names_an_item(check.item, names) else None


def _staff_who_could_help(
    db: DbSession, actor: Actor, user_id: uuid.UUID, shop_ids: list[uuid.UUID]
) -> int:
    """Other active members of staff who handle cases and could act for this
    account (not its owner, not in one of its shops)."""
    roles = [role.value for role in STAFF_PERMISSIONS[StaffCapability.HANDLE_CASES]]
    query = (
        select(func.count())
        .select_from(StaffMember)
        .where(
            StaffMember.is_active,
            StaffMember.role.in_(roles),
            StaffMember.user_id != actor.user_id,
            StaffMember.user_id != user_id,
        )
    )
    if shop_ids:
        query = query.where(
            ~exists().where(
                SellerMember.user_id == StaffMember.user_id,
                SellerMember.seller_id.in_(shop_ids),
                SellerMember.is_active,
            )
        )
    return int(db.scalar(query) or 0)


@dataclass(frozen=True, slots=True)
class IssuedCode:
    code: str
    usable_from: datetime
    expires_at: datetime
    needs_approval: bool


def issue_recovery_code(
    db: DbSession, actor: Actor, *, user_id: uuid.UUID, check: RecoveryCheck | None = None
) -> IssuedCode:
    """A one-time recovery code for someone who forgot their password and
    has no Telegram (D-119), only after staff checked details of one of the
    account's own orders (`check`). It works after the waiting period, and
    after a second member of staff approved it when another could help.
    Logged; refused for the staff member's own account and for anyone in a
    shop the staff member belongs to (not your own shop); never for a staff
    account. Replaces any earlier code; the person is told in the app."""
    user = db.get(User, user_id)
    if user is None or user.email is None:
        raise NotFound("account_not_found", "That account has no email address to recover.")
    shops = [seller_id for seller_id, _ in _shops_of(db, user.id)]
    refuse_conflict(
        db, actor, action="account.recovery_code", target_type="user", target_id=user.id,
        seller_ids=shops, account_user_id=user.id,
    )  # fmt: skip
    refusal = _refusal(db, user)
    if refusal is not None:
        raise refusal
    if check is None:
        raise ValidationFailed(
            "recovery_check_required",
            "Ask the person for the code of one of their orders, one item in it and the day "
            "they placed it, and enter them.",
        )
    assert actor.user_id is not None  # a staff session's own account
    order = _matching_order(db, user.id, check)
    if order is None:
        # Logged even though this request fails; which part was wrong is
        # never said, to staff or in the log.
        with session_scope() as side:
            audit.record_by(side, actor, _CHECK_FAILED, "user", user.id)
        raise Conflict(
            "recovery_details_wrong",
            "Those details do not match this account's orders. Make no code.",
        )
    user = _lock_user(db, user.id)
    now = _now()
    recovery_codes.revoke_open(db, user.id, now, RevokedReason.REPLACED)
    code = new_numeric_code(RECOVERY_CODE_DIGITS)
    row_id = uuid7()
    usable_from = now + timedelta(hours=settings.get_int(db, "auth.recovery_wait_hours"))
    expires_at = usable_from + timedelta(minutes=settings.get_int(db, "auth.recovery_code_minutes"))
    needs_approval = _staff_who_could_help(db, actor, user.id, shops) > 0
    db.add(
        AccountRecoveryCode(
            id=row_id,
            user_id=user.id,
            code_hash=_code_hash(row_id, code),
            issued_by_user_id=actor.user_id,
            created_at=now,
            usable_from=usable_from,
            expires_at=expires_at,
            needs_approval=needs_approval,
            checked_order_id=order.id,
        )
    )
    db.flush()
    # The code itself is never logged or stored: only who made one, for
    # whom, when, after checking which order.
    audit.record_by(
        db, actor, "account.recovery_code_issued", "user", user.id,
        after={
            "code_id": str(row_id), "usable_from": usable_from.isoformat(),
            "expires_at": expires_at.isoformat(), "needs_approval": needs_approval,
            "checked_order": order.code,
        },
    )  # fmt: skip
    security.tell(db, user, security.RECOVERY_CODE_ISSUED)
    return IssuedCode(
        code=code, usable_from=usable_from, expires_at=expires_at, needs_approval=needs_approval
    )


@dataclass(frozen=True, slots=True)
class AwaitingApproval:
    """A code waiting for a second member of staff (P-119-21)."""

    code_id: uuid.UUID
    user_id: uuid.UUID
    email: str
    issued_by: str | None
    issued_by_you: bool
    requested_at: datetime
    usable_from: datetime
    expires_at: datetime
    checked_order: str | None


def waits_for_approval(now: datetime) -> ColumnElement[bool]:
    """A code that a second member of staff must approve before it works (P-119-21)."""
    return and_(
        AccountRecoveryCode.needs_approval,
        AccountRecoveryCode.approved_at.is_(None),
        AccountRecoveryCode.used_at.is_(None),
        AccountRecoveryCode.revoked_at.is_(None),
        AccountRecoveryCode.expires_at > now,
    )


def awaiting_approval(db: DbSession, actor: Actor) -> list[AwaitingApproval]:
    now = _now()
    issuer = aliased(User, name="issuer")
    rows = db.execute(
        select(
            AccountRecoveryCode,
            User.email,
            issuer.name.label("issuer_name"),
            Order.code.label("order_code"),
        )
        .join(User, User.id == AccountRecoveryCode.user_id)
        .join(issuer, issuer.id == AccountRecoveryCode.issued_by_user_id)
        .outerjoin(Order, Order.id == AccountRecoveryCode.checked_order_id)
        .where(waits_for_approval(now))
        .order_by(AccountRecoveryCode.created_at)
    ).all()
    return [
        AwaitingApproval(
            code_id=row.AccountRecoveryCode.id,
            user_id=row.AccountRecoveryCode.user_id,
            email=row.email or "",
            issued_by=row.issuer_name,
            issued_by_you=row.AccountRecoveryCode.issued_by_user_id == actor.user_id,
            requested_at=row.AccountRecoveryCode.created_at,
            usable_from=row.AccountRecoveryCode.usable_from,
            expires_at=row.AccountRecoveryCode.expires_at,
            checked_order=row.order_code,
        )
        for row in rows
    ]


def _waiting_code(db: DbSession, code_id: uuid.UUID, now: datetime) -> AccountRecoveryCode:
    row = db.scalar(
        select(AccountRecoveryCode)
        .where(AccountRecoveryCode.id == code_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if (
        row is None
        or row.used_at is not None
        or row.revoked_at is not None
        or row.expires_at <= now
    ):
        raise NotFound("recovery_request_not_found", "That recovery request is not open any more.")
    return row


def _refuse_conflict_for(
    db: DbSession, actor: Actor, row: AccountRecoveryCode, action: str
) -> None:
    refuse_conflict(
        db, actor, action=action, target_type="user", target_id=row.user_id,
        seller_ids=[seller_id for seller_id, _ in _shops_of(db, row.user_id)],
        account_user_id=row.user_id,
    )  # fmt: skip


def approve_recovery_code(db: DbSession, actor: Actor, code_id: uuid.UUID) -> RecoveryRequest:
    """A second member of staff approves a code (P-119-21): never the one
    who made it, and the not-your-own-shop rule applies."""
    now = _now()
    row = _waiting_code(db, code_id, now)
    _refuse_conflict_for(db, actor, row, "account.recovery_approve")
    if row.issued_by_user_id == actor.user_id:
        raise PermissionDenied(
            "recovery_approval_by_someone_else",
            "Another member of staff must approve a code you made.",
        )
    if not row.needs_approval or row.approved_at is not None:
        raise Conflict("recovery_not_waiting_for_approval", "This code needs no approval now.")
    row.approved_by_user_id = actor.user_id
    row.approved_at = now
    db.flush()
    audit.record_by(
        db, actor, "account.recovery_code_approved", "user", row.user_id,
        after={"code_id": str(row.id)},
    )  # fmt: skip
    request = _request_of(row, now)
    assert request is not None
    return request


def reject_recovery_code(db: DbSession, actor: Actor, code_id: uuid.UUID) -> None:
    """Staff stop a code before it is used: not approved, or withdrawn by
    whoever made it. The person is told in the app."""
    now = _now()
    row = _waiting_code(db, code_id, now)
    _refuse_conflict_for(db, actor, row, "account.recovery_reject")
    row.revoked_at = now
    row.revoked_reason = RevokedReason.REJECTED.value
    db.flush()
    audit.record_by(
        db, actor, "account.recovery_code_rejected", "user", row.user_id,
        after={"code_id": str(row.id)},
    )  # fmt: skip
    notifications.notify(db, row.user_id, "auth.recovery_cancelled")


def _recovery_refused() -> AppError:
    return AppError(
        "recovery_code_invalid",
        "That email address and code do not match, the code does not work yet, or it has "
        f"expired. Ask {BRAND} staff when it works.",
        status_code=400,
    )


def _code_is_right(row: AccountRecoveryCode | None, digits: str, now: datetime) -> bool:
    return (
        row is not None
        and _usable(row, now)
        and constant_time_equal(bytes(row.code_hash), _code_hash(row.id, digits))
    )


def recover_with_code(
    db: DbSession,
    *,
    raw_email: str,
    code: str,
    new_password: str,
    ip: str | None,
    user_agent: str | None,
    previous_session_token: str | None,
    browser_token: str | None = None,
) -> tuple[User, str]:
    """The person's email address, the code staff gave them and a new
    password: the password is replaced, every session of the account ends,
    and this browser is signed in. One answer for every wrong case.

    A valid, unused code always works, whatever the lock (D-119, review D1):
    it is checked before any limit, and wrong tries never end it. Only a
    wrong try is counted and may be refused for its place."""
    email = _parse_counted(db, raw_email, ip, whose=_MAKING_OR_RECOVERING)
    # The new password's rules are checked first, so a weak one never uses
    # up the code. It is hashed only once the code is right.
    minimum = _check_new_password(db, new_password, email)
    now = _now()
    digits = _CODE_SEPARATORS.sub("", code)
    user = db.scalar(select(User).where(User.email == email))
    row = recovery_codes.open_code(db, user.id) if user is not None else None
    if user is not None and _code_is_right(row, digits, now):
        # Now for certain, holding both. The account's row always comes first:
        # so this never waits for a link by email being used at the same moment
        # while that waits for this, and a link being made is seen (D-122).
        user = _lock_user(db, user.id)
        row = recovery_codes.open_code(db, user.id, lock=True)
    if user is None or row is None or not _code_is_right(row, digits, now):
        known = _known(db, user, browser_token, now)
        _count_browser(db, known)
        _count_attempt(db, ip, known, whose=_MAKING_OR_RECOVERING)
        _refuse_while_paused(db, email, ip, known, now)
        _count_failure(db, email, ip, known, now)
        raise _recovery_refused()
    if user.status != UserStatus.ACTIVE:
        raise PermissionDenied("account_blocked", "This account cannot sign in.")
    password_hash = hash_password(new_password, min_length=minimum)
    row.used_at = now
    user.password_hash = password_hash
    user.password_changed_at = now
    service.google_ends(db, user)
    recovery_codes.revoke_reset_links(db, user.id, now)
    recovery_codes.end_removal_for_staff(
        db, user.id, now, Actor(type="user", user_id=user.id, ip=ip), "new_password"
    )
    # Whoever knew the old password is signed out everywhere.
    _end_other_sessions(db, user.id, None, now)
    if previous_session_token:
        service.end_session_by_token(db, previous_session_token)
    db.flush()
    token = service.start_session(
        db, user, kind=SessionKind.CUSTOMER, transport="cookie", ip=ip, user_agent=user_agent,
        method=SignInMethod.RECOVERY_CODE,
    )  # fmt: skip
    audit.record_by(
        db, Actor(type="user", user_id=user.id, ip=ip), "account.password_recovered", "user",
        user.id, after={"method": "staff_code", "code_id": str(row.id)},
    )  # fmt: skip
    security.tell(db, user, security.PASSWORD_CHANGED)
    remember_browser(db, user, browser_token, now)
    return user, token


def describe(user: User, session: Session) -> dict[str, Any]:
    """The account's sign-in facts for `GET /me` (D-119)."""
    return {
        "email": user.email,
        "email_confirmed": user.email_confirmed_at is not None,
        "has_password": user.password_hash is not None,
        "sign_in_method": session.sign_in_method,
    }
