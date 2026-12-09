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

**No email can be sent yet** (no domain), so every address stays "not yet
confirmed" (`users.email_confirmed_at` empty) and "Forgot password" works
in two other ways:

* *Through Telegram.* For `TELEGRAM_PROOF_MINUTES` after a sign-in with the
  account's own Telegram account, that session may choose a new password
  without the old one (`change_password`): Telegram has just proved who the
  person is. An older session needs the old password, or a new Telegram
  sign-in (PROVISIONAL P-119-11).
* *Through MarkX staff.* A member of staff who may handle cases checks who
  the person is, then makes a one-time recovery code (`issue_recovery_code`),
  which is logged and follows the not-your-own-shop rule (and not your own
  account); the person enters it with their email address and a new
  password (`recover_with_code`). Staff never see or choose the password.

**Safety.**

* The same answer, the same work (one Argon2id check) and the same counting
  for an unknown email address and a wrong password, so the answer never
  says whether an address has an account.
* Limits like the other sign-ins': wrong passwords per account (email
  address) per network address, then per account from everywhere; and every
  attempt per network address and per network (P-119-2 to P-119-7). An
  unknown address is counted exactly like a known one.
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
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Text, func, literal, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from markx.accounts import service
from markx.accounts.models import (
    EMAIL_MAX_LENGTH,
    TELEGRAM_PROVEN,
    AccountRecoveryCode,
    Session,
    SessionKind,
    SignInMethod,
    User,
    UserStatus,
)
from markx.audit import service as audit
from markx.audit.service import Actor
from markx.core import ratelimit
from markx.core import settings_store as settings
from markx.core.botcheck import REGISTER_ACTION, get_bot_check
from markx.core.codes import new_numeric_code
from markx.core.errors import (
    AppError,
    Conflict,
    NotFound,
    PermissionDenied,
    RateLimited,
    ValidationFailed,
)
from markx.core.ids import uuid7
from markx.core.phone import mask_phone
from markx.core.security import constant_time_equal, hash_password, keyed_hash, verify_password
from markx.notifications import service as notifications
from markx.sellers.models import Seller, SellerMember
from markx.trust.conflict import refuse_conflict

logger = logging.getLogger("markx.accounts.passwords")

# Longer than any password a person types; Argon2id itself has no limit.
MAX_PASSWORD_LENGTH = 256
MAX_NAME_LENGTH = 100
# A recovery code: eight digits, easy to read out on the phone. Five wrong
# tries end it, and it lasts `auth.recovery_code_minutes`.
RECOVERY_CODE_DIGITS = 8
RECOVERY_CODE_MAX_ATTEMPTS = 5
# Adding an email address or changing a password: tries one account may
# make in an hour.
CHANGES_PER_ACCOUNT_PER_HOUR = 10
# PROVISIONAL (P-119-11): how long a sign-in with Telegram proves who the
# person is, so that a new password needs no old one ("Forgot password"
# through Telegram). A session older than this needs the old password, or a
# new sign-in with Telegram.
TELEGRAM_PROOF_MINUTES = 30
_TELEGRAM_PROVEN_METHODS = frozenset(m.value for m in TELEGRAM_PROVEN)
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


def needs_current_password(
    method: str | None, signed_in_at: datetime | None, *, now: datetime | None = None
) -> bool:
    """Whether a new password needs the current one in a session signed in
    with `method` at `signed_in_at` (None: just now). Not within
    `TELEGRAM_PROOF_MINUTES` of a sign-in with Telegram (D-119, P-119-11)."""
    if method not in _TELEGRAM_PROVEN_METHODS:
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
        raise ValidationFailed("email_invalid", "Enter an email address, such as name@example.com.")
    return email


def mask_email(email: str) -> str:
    """For the audit log and staff screens that need no more: a…@example.com."""
    local, _, domain = email.partition("@")
    return f"{local[:1]}…@{domain}"


def _clean_name(raw: str) -> str:
    name = " ".join(raw.split())
    if not name or len(name) > MAX_NAME_LENGTH:
        raise ValidationFailed("name_required", "Enter your name.")
    return name


def _new_password_hash(db: DbSession, password: str, email: str) -> str:
    """Check a new password and return its Argon2id hash."""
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
    return hash_password(password, min_length=minimum)


# -- limits ------------------------------------------------------------------------------


def _email_ref(email: str) -> str:
    """The address in a rate-limit bucket's name: a keyed hash, never the address."""
    return keyed_hash("account-email", email).hex()[:32]


def _count_attempt(db: DbSession, ip: str | None) -> None:
    """Every email sign-in, new account and recovery code counts here, right
    or wrong, per network address and per network (P-119-5, P-119-6)."""
    hour = timedelta(hours=1)
    try:
        ratelimit.hit(
            f"password:ip:{ip or 'unknown'}",
            settings.get_int(db, "auth.password_attempts_per_ip_per_hour"),
            hour,
        )
        ratelimit.hit(
            f"password:net:{service._network_of(ip)}",
            settings.get_int(db, "auth.password_attempts_per_network_per_hour"),
            hour,
        )
    except RateLimited as exc:
        raise RateLimited(
            "password_attempts_paused",
            "Too many tries from here. Please wait and try again, or continue with Telegram.",
            details=exc.details,
        ) from exc


def _failure_buckets(db: DbSession, email: str, ip: str | None) -> list[tuple[str, int, timedelta]]:
    """Wrong passwords for one address: from this network address (P-119-2,
    P-119-3), then from everywhere within an hour (P-119-4)."""
    ref = _email_ref(email)
    return [
        (
            f"password:fail:{ref}:{ip or 'unknown'}",
            settings.get_int(db, "auth.password_failures_before_pause"),
            timedelta(minutes=settings.get_int(db, "auth.password_pause_minutes")),
        ),
        (
            f"password:fail:{ref}",
            settings.get_int(db, "auth.password_failures_per_account_per_hour"),
            timedelta(hours=1),
        ),
    ]


def _refuse_while_paused(db: DbSession, email: str, ip: str | None, now: datetime) -> None:
    for bucket, limit, window in _failure_buckets(db, email, ip):
        if ratelimit.current(bucket, window, now=now) >= limit:
            raise RateLimited(
                "password_sign_in_paused",
                "Too many wrong tries for this email address. Wait a few minutes, or continue "
                "with Telegram.",
                details={"retry_after_seconds": ratelimit.seconds_left(window, now=now)},
            )


def _count_failure(db: DbSession, email: str, ip: str | None, now: datetime) -> None:
    for bucket, limit, window in _failure_buckets(db, email, ip):
        # The count is what matters; this answer stays "not right".
        with contextlib.suppress(RateLimited):
            ratelimit.hit(bucket, limit, window, now=now)


def _not_right() -> AppError:
    # One answer for an unknown address and a wrong password (D-119).
    return AppError(
        "email_password_invalid",
        "That email address or password is not right.",
        status_code=401,
    )


def _lock_email(db: DbSession, email: str) -> None:
    """Two requests for one address at once wait for each other."""
    db.execute(
        select(
            func.pg_advisory_xact_lock(_EMAIL_LOCK_SPACE, func.hashtext(literal(email, type_=Text)))
        )
    )


def _lock_user(db: DbSession, user_id: uuid.UUID) -> User:
    user = db.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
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


def _revoke_open_codes(db: DbSession, user_id: uuid.UUID, now: datetime) -> None:
    db.execute(
        update(AccountRecoveryCode)
        .where(
            AccountRecoveryCode.user_id == user_id,
            AccountRecoveryCode.used_at.is_(None),
            AccountRecoveryCode.revoked_at.is_(None),
        )
        .values(revoked_at=now)
        .execution_options(synchronize_session=False)
    )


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
) -> tuple[User, str]:
    """A new account with a name, an email address and a password, signed in
    at once. The address is not confirmed: MarkX cannot send email yet."""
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
    _count_attempt(db, ip)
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
    email = parse_email(raw_email)
    cleaned = _clean_name(name)
    password_hash = _new_password_hash(db, password, email)
    _lock_email(db, email)
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        # Until MarkX can send email, a new account cannot be made without
        # saying this (PROVISIONAL P-119-9); the limits above slow anyone
        # who tries many addresses.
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
    audit.record_by(
        db, Actor(type="user", user_id=user.id, ip=ip), "account.created", "user", user.id,
        after={"method": "email", "email": mask_email(email)},
    )  # fmt: skip
    token = service.start_session(
        db, user, kind=SessionKind.CUSTOMER, transport="cookie", ip=ip, user_agent=user_agent,
        method=SignInMethod.PASSWORD,
    )  # fmt: skip
    return user, token


def sign_in(
    db: DbSession,
    *,
    raw_email: str,
    password: str,
    ip: str | None,
    user_agent: str | None,
    previous_session_token: str | None,
) -> tuple[User, str]:
    """Email address and password. A wrong password and an unknown address
    get the same answer after the same work, and count the same."""
    _count_attempt(db, ip)
    email = parse_email(raw_email)
    now = _now()
    _refuse_while_paused(db, email, ip, now)
    user = db.scalar(select(User).where(User.email == email))
    if user is None or user.password_hash is None:
        verify_password(service._DUMMY_PASSWORD_HASH, password)
        _count_failure(db, email, ip, now)
        raise _not_right()
    if not verify_password(user.password_hash, password):
        _count_failure(db, email, ip, now)
        raise _not_right()
    if user.status != UserStatus.ACTIVE:
        raise PermissionDenied("account_blocked", "This account cannot sign in.")
    # A new session at every sign-in (blueprint F.4): the old one is retired.
    if previous_session_token:
        service.end_session_by_token(db, previous_session_token)
    had_other_sessions = _had_other_sessions(db, user.id, now)
    token = service.start_session(
        db, user, kind=SessionKind.CUSTOMER, transport="cookie", ip=ip, user_agent=user_agent,
        method=SignInMethod.PASSWORD,
    )  # fmt: skip
    if had_other_sessions:
        notifications.notify(db, user.id, "auth.new_sign_in")
    audit.record_by(
        db, Actor(type="user", user_id=user.id, ip=ip), "auth.password_sign_in", "user", user.id
    )
    return user, token


# -- the signed-in person's own account ----------------------------------------------------


def add_email(
    db: DbSession, user: User, session: Session, *, raw_email: str, password: str, actor: Actor
) -> User:
    """Someone who signs in with Telegram (or an SMS code) adds an email
    address and a password to the same account (D-119). An address that
    belongs to another account is refused: one person, one account."""
    _require_customer_session(session)
    ratelimit.hit(
        f"password:change:user:{user.id}", CHANGES_PER_ACCOUNT_PER_HOUR, timedelta(hours=1)
    )
    email = parse_email(raw_email)
    password_hash = _new_password_hash(db, password, email)
    _lock_email(db, email)
    user = _lock_user(db, user.id)
    if user.email is not None:
        raise Conflict(
            "email_already_added",
            "This account already has an email address. Change its password instead.",
        )
    if db.scalar(select(User.id).where(User.email == email, User.id != user.id)) is not None:
        raise Conflict(
            "email_in_use",
            "This email address belongs to another MarkX account. Use another address, or "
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
            "email_in_use", "This email address belongs to another MarkX account."
        ) from None
    audit.record_by(
        db, actor, "account.email_added", "user", user.id, after={"email": mask_email(email)}
    )
    notifications.notify(db, user.id, "auth.email_added")
    return user


def change_password(
    db: DbSession,
    user: User,
    session: Session,
    *,
    current_password: str | None,
    new_password: str,
    actor: Actor,
) -> User:
    """A new password. The current one is needed, unless this session was
    signed in with the account's own Telegram account in the last
    `TELEGRAM_PROOF_MINUTES`, which has just proved who the person is: that is
    "Forgot password" through Telegram (D-119, P-119-11). Every other session
    of the account ends."""
    _require_customer_session(session)
    ratelimit.hit(
        f"password:change:user:{user.id}", CHANGES_PER_ACCOUNT_PER_HOUR, timedelta(hours=1)
    )
    user = _lock_user(db, user.id)
    if user.email is None or user.password_hash is None:
        raise Conflict("no_password_yet", "Add an email address and a password first.")
    now = _now()
    proven = not needs_current_password(session.sign_in_method, session.created_at, now=now)
    if not proven:
        if not current_password:
            raise ValidationFailed(
                "current_password_required",
                "Enter your current password, or continue with Telegram to choose a new one.",
            )
        _refuse_while_paused(db, user.email, actor.ip, now)
        if not verify_password(user.password_hash, current_password):
            _count_failure(db, user.email, actor.ip, now)
            raise AppError(
                "current_password_wrong", "Your current password is not right.", status_code=400
            )
    user.password_hash = _new_password_hash(db, new_password, user.email)
    user.password_changed_at = now
    _end_other_sessions(db, user.id, session.id, now)
    _revoke_open_codes(db, user.id, now)
    db.flush()
    audit.record_by(
        db, actor, "account.password_changed", "user", user.id,
        after={"confirmed_by": "telegram" if proven else "current_password"},
    )  # fmt: skip
    notifications.notify(db, user.id, "auth.password_changed")
    return user


# -- recovery through MarkX staff -----------------------------------------------------------


def _code_hash(code_id: uuid.UUID, code: str) -> bytes:
    return keyed_hash("account-recovery", str(code_id), code)


@dataclass(frozen=True, slots=True)
class FoundAccount:
    """What a member of staff sees to check who they are helping: no more."""

    user_id: uuid.UUID
    name: str | None
    email: str
    phone_masked: str | None
    telegram_connected: bool
    created_at: datetime
    shops: list[str]
    is_staff: bool
    open_code_expires_at: datetime | None


def _shops_of(db: DbSession, user_id: uuid.UUID) -> list[tuple[uuid.UUID, str]]:
    rows = db.execute(
        select(Seller.id, Seller.trade_name)
        .join(SellerMember, SellerMember.seller_id == Seller.id)
        .where(SellerMember.user_id == user_id, SellerMember.is_active)
        .order_by(Seller.trade_name)
    ).all()
    return [(row.id, row.trade_name) for row in rows]


def find_account(db: DbSession, actor: Actor, *, raw_email: str) -> FoundAccount:
    """The account with an email address, for the recovery tool. The look-up
    is written to the audit log."""
    email = parse_email(raw_email)
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        raise NotFound("account_not_found", "No account has this email address.")
    now = _now()
    open_code = db.scalar(
        select(AccountRecoveryCode.expires_at).where(
            AccountRecoveryCode.user_id == user.id,
            AccountRecoveryCode.used_at.is_(None),
            AccountRecoveryCode.revoked_at.is_(None),
            AccountRecoveryCode.expires_at > now,
        )
    )
    audit.record_by(db, actor, "account.recovery_lookup", "user", user.id)
    return FoundAccount(
        user_id=user.id,
        name=user.name,
        email=email,
        phone_masked=mask_phone(user.phone) if user.phone else None,
        telegram_connected=user.telegram_id is not None,
        created_at=user.created_at,
        shops=[name for _, name in _shops_of(db, user.id)],
        is_staff=service.active_staff_for(db, user.id) is not None,
        open_code_expires_at=open_code,
    )


@dataclass(frozen=True, slots=True)
class IssuedCode:
    code: str
    expires_at: datetime


def issue_recovery_code(db: DbSession, actor: Actor, *, user_id: uuid.UUID) -> IssuedCode:
    """A one-time recovery code for someone who forgot their password and
    has no Telegram to recover with (D-119). Staff check who the person is
    first, outside MarkX. Logged; refused for the staff member's own account
    and for anyone in a shop the staff member belongs to (not your own shop);
    never for a staff account. Replaces any earlier code; the person is told
    in the app."""
    user = db.get(User, user_id)
    if user is None or user.email is None:
        raise NotFound("account_not_found", "That account has no email address to recover.")
    refuse_conflict(
        db, actor, action="account.recovery_code", target_type="user", target_id=user.id,
        seller_ids=[seller_id for seller_id, _ in _shops_of(db, user.id)],
        account_user_id=user.id,
    )  # fmt: skip
    if service.active_staff_for(db, user.id) is not None:
        # A staff member's own account is never opened with a code another
        # member of staff made (PROVISIONAL P-119-10).
        raise PermissionDenied(
            "staff_account_not_recoverable",
            "This account belongs to a member of MarkX staff. It cannot be recovered with a code.",
        )
    if user.status != UserStatus.ACTIVE:
        raise PermissionDenied("account_blocked", "This account cannot sign in.")
    assert actor.user_id is not None  # a staff session's own account
    user = _lock_user(db, user.id)
    now = _now()
    _revoke_open_codes(db, user.id, now)
    code = new_numeric_code(RECOVERY_CODE_DIGITS)
    row_id = uuid7()
    expires_at = now + timedelta(minutes=settings.get_int(db, "auth.recovery_code_minutes"))
    db.add(
        AccountRecoveryCode(
            id=row_id,
            user_id=user.id,
            code_hash=_code_hash(row_id, code),
            issued_by_user_id=actor.user_id,
            created_at=now,
            expires_at=expires_at,
        )
    )
    db.flush()
    # The code itself is never logged or stored: only who made one, for whom, when.
    audit.record_by(
        db, actor, "account.recovery_code_issued", "user", user.id,
        after={"code_id": str(row_id), "expires_at": expires_at.isoformat()},
    )  # fmt: skip
    notifications.notify(db, user.id, "auth.recovery_code_issued")
    return IssuedCode(code=code, expires_at=expires_at)


def _recovery_refused() -> AppError:
    return AppError(
        "recovery_code_invalid",
        "That email address and code do not match, or the code has expired. Ask MarkX staff "
        "for a new code.",
        status_code=400,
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
) -> tuple[User, str]:
    """The person's email address, the code staff gave them and a new
    password: the password is replaced, every session of the account ends,
    and this browser is signed in. One answer for every wrong case."""
    _count_attempt(db, ip)
    email = parse_email(raw_email)
    # The new password is checked first, so a weak one never uses up the code.
    password_hash = _new_password_hash(db, new_password, email)
    now = _now()
    _refuse_while_paused(db, email, ip, now)
    digits = _CODE_SEPARATORS.sub("", code)
    user = db.scalar(select(User).where(User.email == email))
    row = None
    if user is not None:
        row = db.scalar(
            select(AccountRecoveryCode)
            .where(
                AccountRecoveryCode.user_id == user.id,
                AccountRecoveryCode.used_at.is_(None),
                AccountRecoveryCode.revoked_at.is_(None),
            )
            .with_for_update()
        )
    usable = row is not None and row.expires_at > now and row.attempts < RECOVERY_CODE_MAX_ATTEMPTS
    if (
        user is None
        or row is None
        or not usable
        or not constant_time_equal(bytes(row.code_hash), _code_hash(row.id, digits))
    ):
        if row is not None and usable:
            row.attempts += 1
            if row.attempts >= RECOVERY_CODE_MAX_ATTEMPTS:
                row.revoked_at = now
            # The wrong try must be remembered even though this request fails.
            db.commit()
        _count_failure(db, email, ip, now)
        raise _recovery_refused()
    assert user is not None
    if user.status != UserStatus.ACTIVE:
        raise PermissionDenied("account_blocked", "This account cannot sign in.")
    row.used_at = now
    user.password_hash = password_hash
    user.password_changed_at = now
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
    notifications.notify(db, user.id, "auth.password_changed")
    return user, token


def describe(user: User, session: Session) -> dict[str, Any]:
    """The account's sign-in facts for `GET /me` (D-119)."""
    return {
        "email": user.email,
        "email_confirmed": user.email_confirmed_at is not None,
        "has_password": user.password_hash is not None,
        "sign_in_method": session.sign_in_method,
    }
