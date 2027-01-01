"""Sign-in, sessions, profiles and addresses (blueprint D.2, F.4, H.2).

Identity is the phone number or, since D-119, the email address. Since the
founder's decision of 9 December 2026 (D-119, replacing "Telegram only",
SI-1) everyone may sign in with an email address and a password
(`passwords.py`), or with Telegram (`telegram_sign_in.py`), which also
confirms the number; staff then add their password and authenticator code
(`staff_step_up`), on top of Telegram only, as before. Sign-in by SMS code
is kept, switched off unless an SMS provider is configured
(`MARKX_SMS_PROVIDER`), as a later backup.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import ipaddress
import json
import logging
import math
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from urllib.parse import parse_qsl

import pyotp
from sqlalchemy import CursorResult, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session as DbSession

from markx.accounts import browsers, recovery_codes, telegram_link
from markx.accounts.models import (
    Address,
    OtpChallenge,
    OtpLock,
    Session,
    SessionKind,
    SignInMethod,
    StaffMember,
    StaffRole,
    TelegramInitDataUse,
    User,
    UserStatus,
)
from markx.accounts.signed_in import after_sign_in
from markx.audit import service as audit
from markx.audit.service import Actor
from markx.core import ratelimit
from markx.core import settings_store as settings
from markx.core.botcheck import get_bot_check
from markx.core.brand import BRAND, BRAND_AM
from markx.core.codes import new_numeric_code
from markx.core.config import get_config
from markx.core.db import get_session_factory
from markx.core.errors import (
    AppError,
    Conflict,
    NotFound,
    PermissionDenied,
    RateLimited,
    ValidationFailed,
)
from markx.core.ids import uuid7
from markx.core.phone import InvalidPhoneNumber, mask_phone, normalize_phone
from markx.core.security import (
    constant_time_equal,
    decrypt_text,
    encrypt_text,
    hash_password,
    hash_token,
    keyed_hash,
    needs_renewal,
    new_token,
    refused_all_the_same,
    sign,
    verify_nobodys_password,
    verify_password,
)
from markx.notifications import sms
from markx.notifications.models import SmsMessage, SmsPurpose, SmsStatus
from markx.rules import service as rules

logger = logging.getLogger("markx.accounts")

OTP_TTL = timedelta(minutes=5)
OTP_MAX_ATTEMPTS = 5
OTP_LOCK = timedelta(minutes=15)
# Failed sign-ins and the lock that follows are settings since D-101
# (`auth.staff_failures_before_lock`, `auth.staff_lock_minutes`, PROVISIONAL
# P-101-4), with these values as their defaults.
STAFF_MAX_FAILED_LOGINS = 5
STAFF_LOCK = timedelta(minutes=15)
TOTP_STEP_SECONDS = 30
# The oldest Mini App start-up data accepted is a setting since D-101
# (`auth.telegram_init_data_max_age_seconds`, PROVISIONAL P-101-3, five
# minutes); this ceiling is the most it may be set to.
TELEGRAM_AUTH_MAX_AGE = timedelta(hours=1)
SESSION_TOUCH_INTERVAL = timedelta(minutes=1)
MAX_ACTIVE_ADDRESSES = 10

# Sessions that may not take the staff step (D-119): the staff step stays on
# top of Telegram (or an SMS code while SMS is on), exactly as before.
_NOT_FOR_STAFF = frozenset(
    {
        SignInMethod.PASSWORD.value,
        SignInMethod.RECOVERY_CODE.value,
        SignInMethod.EMAIL_LINK.value,  # D-122
        SignInMethod.MINI_APP.value,  # D-202: the staff area never opens inside Telegram
        SignInMethod.GOOGLE.value,  # D-205
    }
)


def get_or_create_user_by_phone(db: DbSession, phone: str, language: str = "am") -> User:
    """The account for a normalised phone number, created if nobody has an
    account with it. A phone number never connects Telegram to an existing
    account (F-36, D-121): the person a new account was made for gets in
    with an invitation link from whoever added them
    (`markx.accounts.invitations`), or with an SMS code while SMS is on."""
    user, _ = _get_or_create_user(db, phone, language)
    return user


def _now() -> datetime:
    return datetime.now(UTC)


def parse_phone(raw: str, *, field: str = "phone") -> str:
    """`field`: how the request calls it, so that the page can say it there."""
    try:
        return normalize_phone(raw)
    except InvalidPhoneNumber as exc:
        raise ValidationFailed(
            "phone_invalid",
            "Enter an Ethiopian mobile number, such as 0911 234 567.",
            details={"field": field},
        ) from exc


def csrf_token_for(session_token: str) -> str:
    return sign("csrf", session_token, length=32)


# --------------------------------------------------------------------------- login codes


def _otp_hash(challenge_id: uuid.UUID, code: str) -> bytes:
    return keyed_hash("otp", str(challenge_id), code)


# Wrong SMS codes (D-119; the outside review's D1 and N10, the lesson of M3).
# A code works only in the browser that asked for it (its `markx_browser`
# cookie), so nobody else's guesses can use it up, and wrong codes stop only
# the place they came from, for that number: the network address and the
# network, or, for a browser that has signed in to the number's account
# before, that browser alone. MarkX never locks a whole number any more; a
# "number" lock written by hand is still honoured. Many wrong codes for one
# number from everywhere slow new tries down (one per network every
# `auth.sign_in_slow_seconds`); a known browser is never slowed. The same
# rule as email sign-in (`passwords`), so SMS is safe if it is switched on.
_WHOLE_NUMBER = "number"


def _phone_ref(phone: str) -> str:
    """The number in a rate-limit bucket's name: part of its keyed hash."""
    return sms.phone_reference(phone).hex()[:32]


def _otp_known(db: DbSession, phone: str, browser_token: str | None, now: datetime) -> str | None:
    """The browser's reference when it has signed in to the account that has
    this number before, else None."""
    if browser_token is None:
        return None
    user_id = db.scalar(select(User.id).where(User.phone == phone))
    known = browsers.is_known(db, user_id, browser_token, now)
    return browsers.reference(browser_token) if known else None


def _otp_scopes(ip: str | None, known: str | None) -> list[str]:
    """The locks that apply to one try: the place it comes from."""
    if known is not None:
        return [_WHOLE_NUMBER, f"browser:{known}"]
    return [_WHOLE_NUMBER, f"ip:{ip or 'unknown'}", f"net:{_network_of(ip)}"]


def _lock_remaining(
    db: DbSession, phone: str, now: datetime, scopes: list[str] | None = None
) -> int | None:
    locked_until = db.scalar(
        select(func.max(OtpLock.locked_until)).where(
            OtpLock.phone == phone, OtpLock.scope.in_(scopes or [_WHOLE_NUMBER])
        )
    )
    if locked_until is not None and locked_until > now:
        return int((locked_until - now).total_seconds()) + 1
    return None


def _refuse_while_locked(db: DbSession, phone: str, now: datetime, scopes: list[str]) -> None:
    remaining = _lock_remaining(db, phone, now, scopes)
    if remaining is not None:
        raise RateLimited(
            "otp_locked",
            "Too many wrong codes. Try again in a few minutes.",
            details={"retry_after_seconds": remaining},
        )


def _lock_place(db: DbSession, phone: str, scope: str, now: datetime) -> None:
    db.execute(
        pg_insert(OtpLock)
        .values(phone=phone, scope=scope, locked_until=now + OTP_LOCK)
        .on_conflict_do_update(
            index_elements=[OtpLock.phone, OtpLock.scope], set_={"locked_until": now + OTP_LOCK}
        )
    )


def _number_failures(db: DbSession, phone: str) -> tuple[str, int, timedelta]:
    """Wrong codes for one number from everywhere in an hour (P-119-17):
    they slow new tries down, never lock anyone out."""
    return (
        f"otp:fail:{_phone_ref(phone)}",
        settings.get_int(db, "auth.otp_failures_per_number_per_hour"),
        timedelta(hours=1),
    )


def _otp_slow_down(
    db: DbSession, phone: str, ip: str | None, known: str | None, now: datetime
) -> None:
    if known is not None:
        return
    bucket, limit, window = _number_failures(db, phone)
    if ratelimit.current(bucket, window, now=now) < limit:
        return
    try:
        ratelimit.hit(
            f"otp:slow:{_phone_ref(phone)}:{_network_of(ip)}",
            1,
            timedelta(seconds=settings.get_int(db, "auth.sign_in_slow_seconds")),
            now=now,
        )
    except RateLimited as exc:
        raise RateLimited(
            "otp_slowed",
            "Many wrong codes were tried for this number. Please wait a minute, then try again.",
            details=exc.details,
        ) from exc


def _count_otp_failure(
    db: DbSession,
    phone: str,
    ip: str | None,
    known: str | None,
    now: datetime,
    *,
    used_up: bool,
) -> bool:
    """Count one wrong code where it came from; lock that place once it has
    had its share, or when the code itself is used up. Returns whether the
    place is now locked."""
    with contextlib.suppress(RateLimited):
        bucket, limit, window = _number_failures(db, phone)
        ratelimit.hit(bucket, limit, window, now=now)
    ref = _phone_ref(phone)
    places: list[tuple[str, int]] = (
        [(f"browser:{known}", OTP_MAX_ATTEMPTS)]
        if known is not None
        else [
            (f"ip:{ip or 'unknown'}", OTP_MAX_ATTEMPTS),
            (f"net:{_network_of(ip)}", settings.get_int(db, "auth.otp_failures_per_network")),
        ]
    )
    locked = False
    for i, (scope, limit) in enumerate(places):
        try:
            count = ratelimit.hit(f"otp:fail:{ref}:{scope}", limit, OTP_LOCK, now=now)
        except RateLimited:
            count = limit + 1
        if count >= limit or (used_up and i == 0):
            _lock_place(db, phone, scope, now)
            locked = True
    return locked


def _otp_text(code: str, language: str) -> str:
    if language == "en":
        return f"{BRAND} code: {code}. It expires in 5 minutes. Never share it."
    return f"የ{BRAND_AM} ኮድ፦ {code}። በ5 ደቂቃ ውስጥ ያበቃል። ለማንም አያጋሩ።"


# The statuses after which a number waits out the cooldown: everything except
# a message the provider certainly did not take, so a failed send can be
# retried by the person at once (the hourly limits still apply).
_COOLDOWN_STATUSES = tuple(s.value for s in SmsStatus if s is not SmsStatus.FAILED)


def _refuse_too_early_resend(
    db: DbSession, phone: str, known_hash: bytes | None = None
) -> datetime:
    """The per-number resend cooldown (D-089). The transaction lock makes two
    requests for one number at the same moment wait for each other, so only
    one of them can send. Returns the time read once the lock is held, which
    the new challenge and its delivery record then carry. For a browser that
    has signed in to the number's account before (`known_hash`, D-119), only
    the codes it asked for itself count: strangers asking for codes for the
    number never make its owner wait."""
    db.execute(
        text("select pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"otp-cooldown:{phone}"},
    )
    now = _now()
    cooldown = settings.get_int(db, "auth.otp_resend_cooldown_seconds")
    if cooldown <= 0:
        return now
    conditions = [
        SmsMessage.phone_ref == sms.phone_reference(phone),
        SmsMessage.purpose == SmsPurpose.LOGIN_CODE.value,
        SmsMessage.status.in_(_COOLDOWN_STATUSES),
        SmsMessage.created_at > now - timedelta(seconds=cooldown),
    ]
    if known_hash is not None:
        conditions.append(
            SmsMessage.otp_challenge_id.in_(
                select(OtpChallenge.id).where(
                    OtpChallenge.phone == phone, OtpChallenge.browser_hash == known_hash
                )
            )
        )
    last = db.scalar(select(func.max(SmsMessage.created_at)).where(*conditions))
    if last is None:
        return now
    wait = math.ceil((last + timedelta(seconds=cooldown) - now).total_seconds())
    if wait > 0:
        raise RateLimited(
            "otp_resend_too_soon",
            "A code was just sent to this number. Wait a moment before asking for another.",
            details={"retry_after_seconds": wait},
        )
    return now


def _refuse_while_sms_is_off() -> None:
    """Decision SI-1 (D-101): sign-in by SMS is switched off unless an SMS
    provider is configured. Checked first, so nothing is counted or sent."""
    if not get_config().sms_on:
        raise AppError(
            "sms_sign_in_off",
            "Signing in with an SMS code is switched off. Sign in with an email address or Telegram.",
            status_code=403,
        )


def _network_of(ip: str | None) -> str:
    """The network an address belongs to, for the per-network SMS share
    (P-101-7): the first three parts of an IPv4 address, or the /64 of an
    IPv6 address, which one subscriber usually holds whole."""
    if not ip:
        return "unknown"
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return "unknown"
    prefix = 24 if address.version == 4 else 64
    return str(ipaddress.ip_network(f"{address}/{prefix}", strict=False))


def _share(budget: int, percent: int, hourly: int) -> int:
    """A share of the daily budget. Never less than one hour's allowance
    under the hourly limit, so a small budget does not lock an honest person
    out of a retry; with the default budget (500) every share is larger."""
    return max(1, hourly, budget * percent // 100)


def _spend_sms_budget(db: DbSession, phone: str, ip: str | None, known: str | None = None) -> None:
    """The daily SMS budget and the shares of it (audit M2, D-101). No one
    phone number, address or network may use more than its share of the
    day's budget, so nobody alone can spend it and stop everyone's codes;
    the budget itself stays the final limit. The worker warns the founder
    when 80% of it is spent (`ops.checks.sms_budget`). A browser that has
    signed in to the number's account before has the number's share to
    itself (D-119): strangers cannot spend it for the owner."""
    day = timedelta(days=1)
    budget = settings.get_int(db, "auth.sms_daily_budget")
    per_phone = settings.get_int(db, "auth.otp_per_phone_per_hour")
    per_ip = settings.get_int(db, "auth.otp_per_ip_per_hour")
    phone_bucket = f"sms:daily:phone:{phone}" + (f":browser:{known}" if known else "")
    for bucket, key, hourly in (
        (phone_bucket, "auth.sms_daily_share_per_phone_percent", per_phone),
        (f"sms:daily:ip:{ip or 'unknown'}", "auth.sms_daily_share_per_ip_percent", per_ip),
        (f"sms:daily:net:{_network_of(ip)}", "auth.sms_daily_share_per_network_percent", per_ip),
    ):
        try:
            ratelimit.hit(bucket, _share(budget, settings.get_int(db, key), hourly), day)
        except RateLimited as exc:
            raise RateLimited(
                "sms_share_spent",
                "Too many codes were sent from here today. Please try again tomorrow.",
                details=exc.details,
            ) from exc
    try:
        ratelimit.hit("sms:daily", budget, day)
    except RateLimited as exc:
        logger.error("daily SMS budget is spent; sending stopped")
        raise AppError(
            "sms_budget_spent",
            "Codes by SMS are paused for today. Please try again tomorrow.",
            status_code=503,
        ) from exc


def request_login_code(
    db: DbSession,
    *,
    raw_phone: str,
    ip: str | None,
    bot_token: str | None,
    browser_token: str,
    language: str = "am",
) -> str:
    """Send a six-digit login code that works only in the browser that asked
    for it (`browser_token`, D-119). Returns the normalised phone number."""
    _refuse_while_sms_is_off()
    phone = parse_phone(raw_phone)
    now = _now()

    if not get_bot_check().verify(bot_token, ip):
        raise PermissionDenied("bot_check_failed", "We could not confirm you are a person.")

    known = _otp_known(db, phone, browser_token, now)
    _refuse_while_locked(db, phone, now, _otp_scopes(ip, known))

    this_browser = browsers.browser_hash(browser_token)
    now = _refuse_too_early_resend(db, phone, this_browser if known else None)

    hour = timedelta(hours=1)
    # Strangers asking for codes for a number never use up the allowance of
    # a browser that has signed in to its account before (D-119).
    ratelimit.hit(
        f"otp:phone:{phone}" + (f":browser:{known}" if known else ""),
        settings.get_int(db, "auth.otp_per_phone_per_hour"),
        hour,
    )
    # A caller with no identifiable address shares one bucket: fail safe, not open.
    ratelimit.hit(
        f"otp:ip:{ip or 'unknown'}", settings.get_int(db, "auth.otp_per_ip_per_hour"), hour
    )
    _spend_sms_budget(db, phone, ip, known)

    # Only the newest code for a number in this browser is valid. Since
    # D-119 a request elsewhere no longer cancels it: a stranger asking for
    # a code for the number cannot cancel the owner's.
    db.execute(
        update(OtpChallenge)
        .where(
            OtpChallenge.phone == phone,
            OtpChallenge.browser_hash == this_browser,
            OtpChallenge.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )
    code = new_numeric_code(6)
    text_to_send = _otp_text(code, language)
    challenge_id = uuid7()
    db.add(
        OtpChallenge(
            id=challenge_id,
            phone=phone,
            code_hash=_otp_hash(challenge_id, code),
            expires_at=now + OTP_TTL,
            ip=ip,
            browser_hash=this_browser,
        )
    )
    sender = sms.get_sms_sender()
    # The delivery record holds no text and no code (D-089); it is committed
    # with the challenge, so the cooldown sees it before the SMS goes out.
    record = sms.record_message(
        db,
        purpose=SmsPurpose.LOGIN_CODE,
        phone=phone,
        text=text_to_send,
        provider=sender.provider,
        now=now,
        otp_challenge_id=challenge_id,
    )
    # The code goes straight to the SMS adapter and is never written to the
    # outbox or a log: only its keyed hash is stored (blueprint D.2). One
    # attempt only: a login code is never resent automatically.
    db.commit()
    try:
        sms.send_recorded(db, record, sender, phone=phone, text=text_to_send)
    except sms.SmsSendError as exc:
        logger.error(
            "sending a login code failed",
            extra={"phone": mask_phone(phone), "sms_error": exc.code.value},
        )
        raise AppError(
            "sms_send_failed", "We could not send the code. Please try again.", status_code=503
        ) from exc
    return phone


def _get_or_create_user(db: DbSession, phone: str, language: str) -> tuple[User, bool]:
    user = db.scalar(select(User).where(User.phone == phone))
    if user is not None:
        return user, False
    # Two first sign-ins for one number may race; the unique index decides.
    inserted = db.execute(
        pg_insert(User)
        .values(id=uuid7(), phone=phone, language=language)
        .on_conflict_do_nothing(index_elements=[User.phone])
        .returning(User.id)
    ).scalar_one_or_none()
    user = db.scalar(select(User).where(User.phone == phone))
    assert user is not None
    return user, inserted is not None


def verify_login_code(
    db: DbSession,
    *,
    raw_phone: str,
    code: str,
    ip: str | None,
    user_agent: str | None,
    transport: str = "cookie",
    language: str = "am",
    previous_session_token: str | None = None,
    browser_token: str | None = None,
    rules_seen: dict[str, int] | None = None,
) -> tuple[User, str, bool]:
    """Check a login code, in the browser that asked for it (D-119).
    Returns (user, session token, is_new_account)."""
    _refuse_while_sms_is_off()
    phone = parse_phone(raw_phone)
    now = _now()

    known = _otp_known(db, phone, browser_token, now)
    _refuse_while_locked(db, phone, now, _otp_scopes(ip, known))
    _otp_slow_down(db, phone, ip, known, now)

    challenge = (
        db.scalar(
            select(OtpChallenge)
            .where(
                OtpChallenge.phone == phone,
                OtpChallenge.browser_hash == browsers.browser_hash(browser_token),
                OtpChallenge.consumed_at.is_(None),
            )
            .order_by(OtpChallenge.created_at.desc())
            .limit(1)
            .with_for_update()
        )
        if browser_token is not None
        else None
    )
    if challenge is None or challenge.expires_at <= now or challenge.attempts >= OTP_MAX_ATTEMPTS:
        raise AppError("otp_expired", "This code has expired. Ask for a new one.")

    if not constant_time_equal(bytes(challenge.code_hash), _otp_hash(challenge.id, code.strip())):
        challenge.attempts += 1
        attempts_left = OTP_MAX_ATTEMPTS - challenge.attempts
        if attempts_left <= 0:
            challenge.consumed_at = now
        locked = _count_otp_failure(db, phone, ip, known, now, used_up=attempts_left <= 0)
        # The failed attempt must be remembered even though this request fails.
        db.commit()
        if locked:
            raise RateLimited(
                "otp_locked",
                "Too many wrong codes. Try again in a few minutes.",
                details={"retry_after_seconds": int(OTP_LOCK.total_seconds())},
            )
        raise AppError(
            "otp_invalid", "That code is not right.", details={"attempts_left": attempts_left}
        )

    challenge.consumed_at = now
    user, is_new = _get_or_create_user(db, phone, language)
    if is_new:
        rules.registered(db, user, rules_seen)
    if user.status != UserStatus.ACTIVE:
        raise PermissionDenied("account_blocked", "This account cannot sign in.")
    telegram_link._lock_user(db, user.id)  # so nothing begins meanwhile
    if recovery_codes.telegram_removal_waits(db, user.id):
        # The number came with the Telegram account that is being taken off (D-135).
        raise PermissionDenied(
            "number_does_not_sign_in",
            "This number does not sign in to this account now. Sign in with the account's email "
            "address and password.",
        )

    if previous_session_token:
        end_previous_session(db, user, previous_session_token)
    signed_in_elsewhere = (
        db.scalar(
            select(Session.id)
            .where(
                Session.user_id == user.id, Session.revoked_at.is_(None), Session.expires_at > now
            )
            .limit(1)
        )
        is not None
    )
    token = start_session(
        db, user, kind=SessionKind.CUSTOMER, transport=transport, ip=ip, user_agent=user_agent,
        method=SignInMethod.SMS,
    )  # fmt: skip
    after_sign_in(
        db, user, browser_token=browser_token, now=now,
        actor=Actor(type="user", user_id=user.id, ip=ip),
        is_new_account=is_new, signed_in_elsewhere=signed_in_elsewhere,
    )  # fmt: skip
    return user, token, is_new


# --------------------------------------------------------------------------- sessions


def start_session(
    db: DbSession,
    user: User,
    *,
    kind: SessionKind,
    transport: str,
    ip: str | None,
    user_agent: str | None,
    method: SignInMethod | None = None,
) -> str:
    """A new session. `method` says how it was signed in (D-119); every sign-in
    of the API passes one (a test helper may leave it out)."""
    config = get_config()
    now = _now()
    if kind == SessionKind.STAFF:
        idle = timedelta(minutes=config.staff_session_idle_minutes)
        maximum = timedelta(minutes=config.staff_session_max_minutes)
    else:
        idle = timedelta(minutes=config.customer_session_idle_minutes)
        maximum = timedelta(minutes=config.customer_session_max_minutes)
    token = new_token()
    db.add(
        Session(
            user_id=user.id,
            token_hash=hash_token(token),
            kind=kind.value,
            transport=transport,
            sign_in_method=method.value if method is not None else None,
            created_at=now,
            last_seen_at=now,
            idle_expires_at=now + idle,
            expires_at=now + maximum,
            ip=ip,
            user_agent=(user_agent or "")[:300] or None,
        )
    )
    user.last_seen_at = now
    db.flush()
    return token


def resolve_session(db: DbSession, token: str) -> tuple[Session, User] | None:
    """The live session for a token, or None. Slides the idle expiry forward."""
    now = _now()
    session = db.scalar(select(Session).where(Session.token_hash == hash_token(token)))
    if (
        session is None
        or session.revoked_at is not None
        or session.expires_at <= now
        or session.idle_expires_at <= now
    ):
        return None
    user = db.get(User, session.user_id)
    if user is None or user.status != UserStatus.ACTIVE:
        return None
    if now - session.last_seen_at >= SESSION_TOUCH_INTERVAL:
        config = get_config()
        idle_minutes = (
            config.staff_session_idle_minutes
            if session.kind == SessionKind.STAFF
            else config.customer_session_idle_minutes
        )
        # Written at once, in a transaction of its own. Kept until the request
        # ends, it would hold the session's row while the request asks for the
        # account's; "Sign out on every device" holds that one and waits for
        # this one, and one of the two would end in an error (D-122).
        db.execute(
            update(Session)
            .where(Session.id == session.id)
            .values(
                last_seen_at=now,
                idle_expires_at=min(now + timedelta(minutes=idle_minutes), session.expires_at),
            )
        )
        db.commit()
    return session, user


def end_session(db: DbSession, session: Session) -> None:
    if session.revoked_at is None:
        session.revoked_at = _now()


def end_session_by_token(db: DbSession, token: str) -> None:
    db.execute(
        update(Session)
        .where(Session.token_hash == hash_token(token), Session.revoked_at.is_(None))
        .values(revoked_at=_now())
    )


def end_previous_session(db: DbSession, user: User, token: str) -> None:
    """A new session at every sign-in (blueprint F.4): the old one is retired.
    The account's row comes first: `start_session` writes it next, and whatever
    ends every session of an account holds it while it waits for them, so the
    other way round each would wait for the other (D-122)."""
    db.execute(select(User.id).where(User.id == user.id).with_for_update(key_share=True))
    end_session_by_token(db, token)


def end_all_sessions(db: DbSession, user_id: uuid.UUID) -> int:
    """Sign out everywhere (blueprint D.2)."""
    result = db.execute(
        update(Session)
        .where(Session.user_id == user_id, Session.revoked_at.is_(None))
        .values(revoked_at=_now())
    )
    return int(cast(CursorResult[Any], result).rowcount or 0)


# --------------------------------------------------------------------------- staff


@dataclass(frozen=True, slots=True)
class NewStaff:
    staff: StaffMember
    totp_secret: str
    provisioning_uri: str


def create_staff(
    db: DbSession,
    *,
    raw_phone: str,
    name: str,
    role: StaffRole,
    password: str,
    actor_user_id: uuid.UUID | None,
    ip: str | None = None,
) -> NewStaff:
    """Create a staff account. The authenticator secret is returned once and
    stored only in encrypted form."""
    phone = parse_phone(raw_phone)
    try:
        password_hash = hash_password(password)
    except ValueError as exc:
        raise ValidationFailed("password_too_short", str(exc)) from exc
    user, _ = _get_or_create_user(db, phone, "en")
    if not user.name:
        user.name = name.strip()
    if db.scalar(select(StaffMember.id).where(StaffMember.user_id == user.id)) is not None:
        raise Conflict("staff_exists", "This person already has a staff account.")
    secret = pyotp.random_base32()
    staff = StaffMember(
        user_id=user.id,
        role=role.value,
        password_hash=password_hash,
        totp_secret_encrypted=encrypt_text(secret),
    )
    db.add(staff)
    db.flush()
    audit.record(
        db,
        actor_type="staff" if actor_user_id else "system",
        actor_user_id=actor_user_id,
        action="staff.create",
        target_type="staff_member",
        target_id=staff.id,
        after={"role": role.value, "user_id": str(user.id)},
        ip=ip,
    )
    uri = pyotp.TOTP(secret).provisioning_uri(name=phone, issuer_name=get_config().totp_issuer)
    return NewStaff(staff=staff, totp_secret=secret, provisioning_uri=uri)


def _matching_totp_step(secret: str, code: str, now: datetime) -> int | None:
    """The time step a code belongs to, allowing one step of clock drift."""
    totp = pyotp.TOTP(secret)
    current_step = int(now.timestamp()) // TOTP_STEP_SECONDS
    for step in (current_step, current_step - 1, current_step + 1):
        if constant_time_equal(totp.at(step * TOTP_STEP_SECONDS), code):
            return step
    return None


def _staff_failure() -> AppError:
    # One answer for every failure, a lock included (audit M3): it never
    # says whether a number belongs to staff.
    return AppError(
        "staff_credentials_invalid", "Those sign-in details are not right.", status_code=401
    )


def _staff_lock_window(db: DbSession) -> timedelta:
    return timedelta(minutes=settings.get_int(db, "auth.staff_lock_minutes"))


def _address_lock_bucket(staff: StaffMember, ip: str | None) -> str:
    return f"staff-login:fail:{staff.id}:{ip or 'unknown'}"


def _check_staff_credentials(
    staff: StaffMember, user: User, *, password: str, totp_code: str, now: datetime
) -> int | None:
    """The authenticator code's time step when the password, the code and the
    account are all good; None otherwise. A code already used is refused,
    so it cannot be replayed."""
    password_ok = verify_password(staff.password_hash, password)
    step = None
    if password_ok and staff.totp_secret_encrypted is not None:
        step = _matching_totp_step(
            decrypt_text(staff.totp_secret_encrypted), totp_code.strip(), now
        )
    replayed = (
        step is not None and staff.totp_last_step is not None and step <= staff.totp_last_step
    )
    if (
        not password_ok
        or step is None
        or replayed
        or not staff.is_active
        or user.status != UserStatus.ACTIVE
    ):
        if password_ok:
            # The time never says which of the two was wrong (M3, D-190).
            refused_all_the_same(staff.password_hash, password)
        return None
    if needs_renewal(staff.password_hash):
        # Kept as before D-190: made anew now that it is known and right. The caller holds the row.
        staff.password_hash = hash_password(password)
    return step


def _record_staff_failure(db: DbSession, staff: StaffMember, user: User, ip: str | None) -> None:
    audit.record(
        db,
        actor_type="staff",
        actor_user_id=user.id,
        action="staff.sign_in_failed",
        target_type="staff_member",
        target_id=staff.id,
        ip=ip,
    )


def refuse_locked_staff(staff: StaffMember, now: datetime) -> None:
    if staff.locked_until is not None and staff.locked_until > now:
        raise RateLimited(
            "staff_locked",
            "Too many failed sign-ins. Try again later.",
            details={"retry_after_seconds": int((staff.locked_until - now).total_seconds()) + 1},
        )


def staff_step_failed(
    db: DbSession, staff: StaffMember, user: User, ip: str | None, now: datetime
) -> AppError:
    """One more wrong password or code of the person who holds the Telegram account: counted
    on the staff account itself, written down and committed. Returns what to answer. The
    caller holds the row's lock."""
    staff.failed_logins += 1
    if staff.failed_logins >= settings.get_int(db, "auth.staff_failures_before_lock"):
        staff.failed_logins = 0
        staff.locked_until = now + _staff_lock_window(db)
    _record_staff_failure(db, staff, user, ip)
    db.commit()
    return _staff_failure()


def _open_staff_session(
    db: DbSession,
    staff: StaffMember,
    user: User,
    step: int,
    *,
    ip: str | None,
    user_agent: str | None,
    previous_session_token: str | None,
    method: str,
) -> str:
    staff.failed_logins = 0
    staff.locked_until = None
    staff.totp_last_step = step
    if previous_session_token:
        end_previous_session(db, user, previous_session_token)
    token = start_session(
        db, user, kind=SessionKind.STAFF, transport="cookie", ip=ip, user_agent=user_agent,
        method=SignInMethod.STAFF,
    )  # fmt: skip
    audit.record(
        db,
        actor_type="staff",
        actor_user_id=user.id,
        action="staff.sign_in",
        target_type="staff_member",
        target_id=staff.id,
        after={"method": method},
        ip=ip,
    )
    return token


def staff_sign_in(
    db: DbSession,
    *,
    raw_phone: str,
    password: str,
    totp_code: str,
    ip: str | None,
    user_agent: str | None,
    previous_session_token: str | None = None,
) -> tuple[User, StaffMember, str]:
    """Phone number, password and authenticator code (blueprint C.5).

    Since decision SI-1 (D-101) staff sign in with Telegram first and then
    add their password and code (`staff_step_up`). This way, without
    Telegram, is refused while SMS is switched off (PROVISIONAL P-101-8): a
    server where everyone signs in with Telegram has no way around it. It
    stays for when SMS is switched back on as the backup, and on a laptop.

    Audit M3: failures lock the staff account only for the network address
    they came from (P-101-4), so an outsider who types a staff member's
    number locks out nobody but themselves; a lock answers exactly like a
    wrong password, so nothing says the number belongs to staff; and many
    failures on one account alert the founder (`ops.checks`, P-101-5).
    """
    if not get_config().sms_on:
        raise PermissionDenied(
            "staff_telegram_required",
            "Staff sign in with Telegram first, then with their password and code.",
        )
    ratelimit.hit(f"staff-login:ip:{ip or 'unknown'}", 30, timedelta(minutes=15))
    failure = _staff_failure()
    try:
        phone = normalize_phone(raw_phone)
    except InvalidPhoneNumber:
        verify_nobodys_password(password)
        raise failure from None

    now = _now()
    row = db.execute(
        select(StaffMember, User)
        .join(User, User.id == StaffMember.user_id)
        .where(User.phone == phone)
        .with_for_update(of=StaffMember)
    ).first()
    if row is None:
        # The time stays the same whether or not the number belongs to staff.
        verify_nobodys_password(password)
        raise failure
    staff, user = row
    window = _staff_lock_window(db)
    bucket = _address_lock_bucket(staff, ip)
    limit = settings.get_int(db, "auth.staff_failures_before_lock")
    locked = ratelimit.current(bucket, window, now=now) >= limit or (
        # A lock from the staff member's own Telegram-verified step
        # (`staff_step_up`), which only they can cause.
        staff.locked_until is not None and staff.locked_until > now
    )
    if locked:
        # The same work and the same answer as a wrong password (M3), whatever was typed.
        verify_nobodys_password(password)
        raise failure

    step = _check_staff_credentials(staff, user, password=password, totp_code=totp_code, now=now)
    if step is None:
        # The count is what matters; the answer stays the same.
        with contextlib.suppress(RateLimited):
            ratelimit.hit(bucket, limit, window, now=now)
        _record_staff_failure(db, staff, user, ip)
        db.commit()
        raise failure

    token = _open_staff_session(
        db, staff, user, step, ip=ip, user_agent=user_agent,
        previous_session_token=previous_session_token, method="phone_password",
    )  # fmt: skip
    return user, staff, token


def staff_step_up(
    db: DbSession,
    *,
    session: Session,
    user: User,
    password: str,
    totp_code: str,
    ip: str | None,
    user_agent: str | None,
    session_token: str,
) -> tuple[User, StaffMember, str]:
    """A staff member who signed in with Telegram adds their password and
    authenticator code (D-101): the existing second step on top of
    Telegram. The signed-in session is replaced by a staff session.

    Only the person holding the Telegram account can get this far, so here
    failures lock the staff account itself, as before D-101, and the lock
    may say so: it tells the person nothing about anyone else."""
    if session.kind != SessionKind.CUSTOMER:
        raise PermissionDenied(
            "customer_session_required", "Sign in with Telegram first, then add your password."
        )
    if session.sign_in_method in _NOT_FOR_STAFF:
        # D-119: staff keep their stronger sign-in, unchanged. An email and a
        # password (or a recovery code) never stand in for Telegram here.
        raise PermissionDenied(
            "staff_telegram_required",
            "Staff sign in with Telegram first, then with their password and code.",
        )
    ratelimit.hit(f"staff-login:ip:{ip or 'unknown'}", 30, timedelta(minutes=15))
    now = _now()
    staff = db.scalar(select(StaffMember).where(StaffMember.user_id == user.id).with_for_update())
    if staff is None:
        verify_nobodys_password(password)
        raise _staff_failure()
    refuse_locked_staff(staff, now)
    step = _check_staff_credentials(staff, user, password=password, totp_code=totp_code, now=now)
    if step is None:
        raise staff_step_failed(db, staff, user, ip, now)
    token = _open_staff_session(
        db, staff, user, step, ip=ip, user_agent=user_agent,
        previous_session_token=session_token, method="telegram",
    )  # fmt: skip
    return user, staff, token


def google_ends(db: DbSession, user: User) -> None:
    """The account came back to its owner without Google (D-205): whoever's account at Google was
    connected to it may be somebody else's, and opens it no more. The caller holds the row."""
    if user.google_sub is None:
        return
    user.google_sub = user.google_email = user.google_linked_at = None
    db.flush()
    audit.record_by(
        db, Actor(type="user", user_id=user.id), "google.unlinked", "user", user.id,
        after={"why": "recovered"},
    )  # fmt: skip


def active_staff_for(db: DbSession, user_id: uuid.UUID) -> StaffMember | None:
    return db.scalar(
        select(StaffMember).where(StaffMember.user_id == user_id, StaffMember.is_active)
    )


# --------------------------------------------------------------------------- Telegram


@dataclass(frozen=True, slots=True)
class TelegramIdentity:
    id: int
    first_name: str | None
    # Of their Telegram, and whether the bot may write to them, as Telegram says (D-202).
    language: str | None = None
    may_write: bool = False


def verify_telegram_init_data(
    init_data: str,
    *,
    now: datetime | None = None,
    db: DbSession | None = None,
    purpose: str | None = None,
) -> TelegramIdentity:
    """Check a Telegram Mini App's signed start-up data (blueprint D.2, F.4).

    Telegram signs the data with a key derived from the bot token. Both the
    signature and the timestamp are verified here, on the server, every time.
    Returns the verified Telegram identity.

    Audit M4 (D-101): with `db`, the data is accepted only for
    `auth.telegram_init_data_max_age_seconds` (PROVISIONAL P-101-3, five
    minutes) instead of an hour; with `purpose` too, only once for that
    purpose. A sign-in marks it used (`telegram_sign_in`), so a copy of it
    cannot start a second session.
    """
    bot_token = get_config().telegram_bot_token
    if not bot_token:
        raise AppError(
            "telegram_not_configured", "Telegram sign-in is not set up.", status_code=503
        )
    invalid = PermissionDenied(
        "telegram_signature_invalid", "Telegram sign-in could not be verified."
    )

    pairs = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=False))
    received_hash = pairs.pop("hash", None)
    if not received_hash or "auth_date" not in pairs:
        raise invalid
    data_check_string = "\n".join(f"{key}={pairs[key]}" for key in sorted(pairs))
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
    if not constant_time_equal(expected, received_hash):
        raise invalid

    try:
        auth_date = datetime.fromtimestamp(int(pairs["auth_date"]), UTC)
    except (ValueError, OverflowError, OSError):
        raise invalid from None
    now = now or _now()
    max_age = TELEGRAM_AUTH_MAX_AGE
    if db is not None:
        max_age = min(
            max_age,
            timedelta(seconds=settings.get_int(db, "auth.telegram_init_data_max_age_seconds")),
        )
    if auth_date > now + timedelta(minutes=1) or now - auth_date > max_age:
        raise PermissionDenied("telegram_data_expired", "Telegram sign-in data is too old.")

    try:
        telegram_user = json.loads(pairs.get("user", ""))
        telegram_id = int(telegram_user["id"])
    except (ValueError, KeyError, TypeError):
        raise invalid from None
    if db is not None and purpose is not None:
        use_init_data_once(db, received_hash, purpose)
    first_name, language = telegram_user.get("first_name"), telegram_user.get("language_code")
    return TelegramIdentity(
        id=telegram_id,
        first_name=first_name if isinstance(first_name, str) else None,
        language=language if isinstance(language, str) else None,
        may_write=telegram_user.get("allows_write_to_pm") is True,
    )


def init_data_digest(signature: str) -> bytes:
    """What is kept of start-up data: a keyed hash of Telegram's signature."""
    return keyed_hash("telegram-init-data", signature)


def use_init_data_once(db: DbSession, signature: str, purpose: str) -> None:
    """Remember signed start-up data as used for `purpose`; refuse it if it
    was used for that purpose before (M4). Committed at once, in its own
    transaction, so a refusal later in the request cannot undo it."""
    digest = init_data_digest(signature)
    with get_session_factory()() as side:
        first = side.execute(
            pg_insert(TelegramInitDataUse)
            .values(digest=digest, purpose=purpose)
            .on_conflict_do_nothing()
            .returning(TelegramInitDataUse.digest)
        ).first()
        side.commit()
    if first is None:
        raise PermissionDenied(
            "telegram_data_used", f"This Telegram sign-in was already used. Open {BRAND} again."
        )


def telegram_sign_in(
    db: DbSession, *, init_data: str, ip: str | None, user_agent: str | None
) -> tuple[User, str]:
    """Sign in a Telegram identity that is already linked to an account."""
    identity = verify_telegram_init_data(init_data, db=db)
    user = db.scalar(select(User).where(User.telegram_id == identity.id))
    if user is None:
        # Nothing is made here. F-35 (D-120): the person chooses between a
        # new account (the Telegram sign-in with their number, which asks
        # again) and signing in with email, then connecting this Telegram
        # account (`POST /me/telegram`).
        raise Conflict(
            "telegram_not_linked",
            f"No {BRAND} account uses this Telegram account yet. Create a new account, or sign "
            "in with your email address and connect Telegram.",
            details={"choices": ["create_account", "sign_in_with_email"]},
        )
    # Looked at again with the account's row held: it may be taken off at this very
    # moment (D-135), and every sign-in with it ends then.
    user = db.scalar(
        select(User)
        .where(User.id == user.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    if user is None or user.telegram_id != identity.id:
        raise Conflict(
            "telegram_not_linked", f"No {BRAND} account uses this Telegram account any more."
        )
    if user.status != UserStatus.ACTIVE:
        raise PermissionDenied("account_blocked", "This account cannot sign in.")
    # Used up only by a sign-in that succeeds (M4), so the same start-up can
    # still sign in once the person has linked this Telegram account.
    use_init_data_once(db, dict(parse_qsl(init_data, keep_blank_values=True))["hash"], "sign_in")
    # Cookies are unreliable in embedded web views, so the Mini App carries its
    # session in a header, issued afresh at each launch (blueprint F.4).
    token = start_session(
        db, user, kind=SessionKind.CUSTOMER, transport="header", ip=ip, user_agent=user_agent,
        method=SignInMethod.MINI_APP,
    )  # fmt: skip
    # No browser to remember in the Mini App; a waiting staff recovery
    # request is still cancelled: the owner is here (D-119).
    after_sign_in(
        db, user, browser_token=None, now=_now(),
        actor=Actor(type="user", user_id=user.id, ip=ip), tell_owner=False,
    )  # fmt: skip
    return user, token


def link_telegram(
    db: DbSession,
    user: User,
    session: Session,
    *,
    init_data: str,
    password: str | None,
    actor: Actor,
) -> None:
    """The Mini App's link (D-093): one Telegram identity per account, and one
    account per Telegram identity. Off unless Telegram linking is switched on."""
    telegram_link.require_linking_available()
    # The shorter window applies (M4); single use does not: linking needs a
    # signed-in MarkX session already, and linking the same Telegram account
    # again changes nothing.
    telegram_id = verify_telegram_init_data(init_data, db=db).id
    telegram_link.link_with_init_data(db, user, session, telegram_id, actor, password=password)


# --------------------------------------------------------------------------- profile


def close_email_hint(db: DbSession, user: User) -> None:
    """For good, on every phone (D-183)."""
    if user.email_hint_closed_at is None:
        user.email_hint_closed_at = _now()
        db.flush()


def update_profile(db: DbSession, user: User, *, name: str | None, language: str | None) -> User:
    if name is not None:
        cleaned = " ".join(name.split())
        user.name = cleaned or None
    if language is not None:
        user.language = language
    db.flush()
    return user


def create_address(
    db: DbSession,
    user: User,
    *,
    recipient_name: str,
    raw_phone: str,
    raw_phone2: str | None,
    delivery_area_id: uuid.UUID,
    landmark: str,
    latitude: float | None,
    longitude: float | None,
    driver_notes: str | None,
    place_name: str | None = None,
) -> Address:
    from markx.delivery import places  # the places module needs the accounts models

    area, typed = places.area_for(db, delivery_area_id, place_name)
    if (latitude is None) != (longitude is None):
        raise ValidationFailed("map_pin_incomplete", "A map pin needs both latitude and longitude.")
    active = db.scalars(
        select(Address.id).where(Address.user_id == user.id, Address.archived_at.is_(None))
    ).all()
    if len(active) >= MAX_ACTIVE_ADDRESSES:
        raise Conflict("too_many_addresses", "Remove an old address before adding another.")
    address = Address(
        user_id=user.id,
        recipient_name=" ".join(recipient_name.split()),
        phone=parse_phone(raw_phone),
        phone2=parse_phone(raw_phone2, field="phone2") if raw_phone2 else None,
        delivery_area_id=area.id,
        place_name=typed,
        landmark=landmark.strip(),
        latitude=latitude,
        longitude=longitude,
        driver_notes=(driver_notes or "").strip() or None,
    )
    db.add(address)
    db.flush()
    return address


def list_addresses(db: DbSession, user_id: uuid.UUID) -> list[Address]:
    return list(
        db.scalars(
            select(Address)
            .where(Address.user_id == user_id, Address.archived_at.is_(None))
            .order_by(Address.created_at.desc())
        )
    )


def get_own_address(db: DbSession, user_id: uuid.UUID, address_id: uuid.UUID) -> Address:
    address = db.scalar(
        select(Address).where(
            Address.id == address_id, Address.user_id == user_id, Address.archived_at.is_(None)
        )
    )
    if address is None:
        # The same answer whether the address is missing or someone else's.
        raise NotFound("address_not_found", "That address was not found.")
    return address


def take_map_point_away(db: DbSession, user_id: uuid.UUID, address_id: uuid.UUID) -> Address:
    """The buyer takes the point on the map off a saved address (D-164). An order keeps the one it
    was placed with, as it keeps the rest of its address."""
    address = get_own_address(db, user_id, address_id)
    address.latitude = address.longitude = None
    db.flush()
    return address


def archive_address(db: DbSession, user_id: uuid.UUID, address_id: uuid.UUID) -> None:
    get_own_address(db, user_id, address_id).archived_at = _now()
