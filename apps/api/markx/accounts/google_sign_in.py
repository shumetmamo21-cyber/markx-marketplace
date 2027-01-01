"""Signing in with Google, and connecting it to an account (D-205).

It is there only on a server that has the two words from Google (`Config.google_on`) and while the
setting `auth.google_enabled` is on. The steps:

1. **The browser asks** (`start`, `start_to_connect`). MarkX makes a word for Google (`state`) and a
   secret that only this browser keeps, in a cookie that no script reads. Stored are keyed hashes of
   both. The question for the answer (`nonce`) and the proof for the code (PKCE) are made from the
   secret each time, and stand nowhere.
2. **The person chooses an account at Google,** which sends the browser to `/google` with a code.
3. **That page hands the code over** (`back`). Only the browser that began can do it, once. MarkX
   asks Google itself who that is (`google.ask_who`).

**Which account.** Google's own number for the person (`sub`) decides, never the address there:

* An account has this number: that account.
* An account has the address, its owner confirmed it, and Google itself vouches for it
  (`google.Person.vouched`): that account. Google is connected to it, and the owner is told.
* An account has the address, but nobody ever confirmed it, or Google does not vouch for it: the
  person signs in once in the old way (`connect_to`), and then Google is connected. Somebody else may
  have written that address there.
* Nobody: MarkX asks before it makes an account (F-35), as after Telegram. The new account has the
  address, confirmed if Google vouches for it, and no password.

**Never for staff** (P-119-10): an account of somebody who is staff now is neither opened nor
connected with Google.

Somebody signed in connects Google on the account page, with the proof that every new way in needs
(D-130), and takes it off again while another way stays (`take_off`). The owner is told of each.
"""

from __future__ import annotations

import base64
import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from markx.accounts import google, passwords, recovery_codes, service, telegram_sign_in
from markx.accounts.models import (
    LANGUAGES,
    GoogleSignIn,
    GoogleSignInStatus,
    Session,
    SignInMethod,
    User,
    UserStatus,
)
from markx.audit import service as audit
from markx.audit.service import Actor
from markx.core import ratelimit
from markx.core import settings_store as settings
from markx.core.errors import AppError, Conflict, PermissionDenied
from markx.core.ids import uuid7
from markx.core.security import keyed_hash, new_token
from markx.notifications import security
from markx.rules import service as rules

logger = logging.getLogger("markx.accounts.google")

MAX_NAME_LENGTH = passwords.MAX_NAME_LENGTH
MAX_NEXT_LENGTH = 2_000


class State(StrEnum):
    NONE = "none"  # nothing of this browser waits
    CHOOSING = "choosing"
    OLD_WAY = "old_way"
    SIGNED_IN = "signed_in"
    CONNECTED = "connected"
    REFUSED = "refused"


class Why(StrEnum):
    """Why somebody could not come in with Google, or not connect it."""

    STOPPED = "stopped"  # they said no at Google
    AWAY = "away"  # Google did not answer
    EXPIRED = "expired"  # it took too long, was used already, or is not for this browser
    NO_ADDRESS = "no_address"  # Google names no address that MarkX can use
    STAFF = "staff"
    BLOCKED = "blocked"
    OTHER_GOOGLE = "other_google"  # the account has another Google account
    IN_USE = "in_use"  # the Google account belongs to another account
    RECENTLY_RECOVERED = "recently_recovered"
    SIGNED_OUT = "signed_out"  # the session that began to connect it is over


@dataclass(frozen=True, slots=True)
class Standing:
    state: State
    why: Why | None = None
    user: User | None = None
    is_new_account: bool = False
    email: str | None = None
    next: str | None = None


# Opens the session of whoever came in. The router's: it knows the browser.
OpenSession = Callable[[User, bool], None]


class _Changed(Exception):
    """An account changed between reading and locking it."""


def _now() -> datetime:
    return datetime.now(UTC)


def available(db: DbSession) -> bool:
    return google.available() and settings.get_bool(db, "auth.google_enabled")


def require_available(db: DbSession) -> None:
    if not available(db):
        raise AppError(
            "google_sign_in_unavailable",
            "Signing in with Google is not available.",
            status_code=503,
        )


def _state_hash(word: str) -> bytes:
    return keyed_hash("google-state", word)


def _browser_hash(secret: str) -> bytes:
    return keyed_hash("google-browser", secret)


def _nonce(secret: str) -> str:
    return keyed_hash("google-nonce", secret).hex()


def _verifier(secret: str) -> str:
    """RFC 7636: 43 letters that only whoever holds the secret, and this server, can make."""
    return base64.urlsafe_b64encode(keyed_hash("google-verifier", secret)).decode().rstrip("=")


# -- 1. the browser asks ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Started:
    address: str
    browser_secret: str
    expires_at: datetime


def _start(
    db: DbSession, *, ip: str | None, language: str, next_page: str | None,
    previous_secret: str | None, user: User | None = None, session: Session | None = None,
) -> Started:  # fmt: skip
    require_available(db)
    ratelimit.hit(
        f"google:sign-in:ip:{ip or 'unknown'}",
        settings.get_int(db, "auth.google_sign_ins_per_ip_per_hour"),
        timedelta(hours=1),
    )
    now = _now()
    if previous_secret:
        _give_up(db, previous_secret, now)
    language = language if language in LANGUAGES else "am"
    # Google sends everybody back to one address. In which language the page is, stands before the word.
    word, secret = f"{language}.{new_token()}", new_token()
    until = now + timedelta(minutes=settings.get_int(db, "auth.google_minutes"))
    db.add(
        GoogleSignIn(
            id=uuid7(), state_hash=_state_hash(word), browser_hash=_browser_hash(secret),
            language=language, next=next_page if next_page and len(next_page) <= MAX_NEXT_LENGTH
            else None, user_id=user.id if user else None,
            session_id=session.id if session else None, created_at=now, expires_at=until,
        )
    )  # fmt: skip
    db.flush()
    challenge = hashlib.sha256(_verifier(secret).encode()).digest()
    return Started(
        address=google.address(
            state=word, nonce=_nonce(secret), language=language,
            challenge=base64.urlsafe_b64encode(challenge).decode().rstrip("="),
        ),
        browser_secret=secret,
        expires_at=until,
    )  # fmt: skip


def start(
    db: DbSession, *, ip: str | None, language: str, next_page: str | None,
    previous_secret: str | None,
) -> Started:  # fmt: skip
    """Somebody presses "Continue with Google"."""
    return _start(
        db, ip=ip, language=language, next_page=next_page, previous_secret=previous_secret
    )


def start_to_connect(
    db: DbSession, user: User, session: Session, *, password: str | None, ip: str | None,
    language: str, previous_secret: str | None,
) -> Started:  # fmt: skip
    """Somebody signed in connects Google: a new way into the account, so it needs the password,
    or a sign-in of the last minutes (D-130)."""
    require_available(db)
    passwords._require_customer_session(session)
    user, now = passwords._lock_user(db, user.id), _now()
    if service.active_staff_for(db, user.id) is not None:
        raise _never_for_staff()
    if user.google_sub is not None:
        raise Conflict("google_connected_already", "Your account has a Google account already.")
    if recovery_codes.telegram_blocked_until(db, user.id, now) is not None:
        raise Conflict(
            "google_after_recovery",
            "This account was recovered a few days ago. For safety no new way to sign in can be "
            "connected yet.",
        )
    passwords.prove_it_is_you(db, user, session, password=password, now=now)
    return _start(
        db, ip=ip, language=language, next_page=None, previous_secret=previous_secret, user=user,
        session=session,
    )  # fmt: skip


def _never_for_staff() -> AppError:
    return PermissionDenied("google_not_for_staff", "Members of staff do not sign in with Google.")


def _give_up(db: DbSession, secret: str, now: datetime) -> None:
    """What this browser began before and did not finish stops working."""
    db.execute(
        update(GoogleSignIn)
        .where(
            GoogleSignIn.browser_hash == _browser_hash(secret), GoogleSignIn.finished_at.is_(None)
        )
        .values(
            status=GoogleSignInStatus.REFUSED.value, finished_at=now, google_sub=None, email=None,
            vouched=None, name=None,
        )
        .execution_options(synchronize_session=False)
    )  # fmt: skip


# -- 2. the browser comes back ------------------------------------------------------------


def _finish(row: GoogleSignIn, status: GoogleSignInStatus, now: datetime) -> None:
    row.status, row.finished_at = status.value, now
    row.google_sub = row.email = row.vouched = row.name = None


def _refuse(db: DbSession, row: GoogleSignIn, why: Why, now: datetime) -> Standing:
    _finish(row, GoogleSignInStatus.REFUSED, now)
    db.flush()
    logger.info("google sign-in refused", extra={"why": why.value})
    return Standing(State.REFUSED, why, next=row.next)


def back(
    db: DbSession, secret: str | None, *, word: str | None, code: str | None,
    session: Session | None, open_session: OpenSession,
) -> Standing:  # fmt: skip
    """The browser is back from Google. Without a code: the person said no there."""
    require_available(db)
    now = _now()
    row = db.scalar(
        select(GoogleSignIn)
        .where(
            GoogleSignIn.state_hash == _state_hash(word or ""),
            GoogleSignIn.browser_hash == _browser_hash(secret or ""),
            GoogleSignIn.status == GoogleSignInStatus.WAITING.value,
            GoogleSignIn.expires_at > now,
        )
        .with_for_update()
    )
    if row is None or secret is None:
        return Standing(State.REFUSED, Why.EXPIRED)
    if not code or len(code) > google.MAX_CODE_LENGTH:
        return _refuse(db, row, Why.STOPPED, now)
    # Kept at once, whatever becomes of it: a code is used once. And nobody holds a connection to
    # the database while Google is asked.
    row.status, known = GoogleSignInStatus.ASKING.value, row.id
    db.commit()
    who: google.Person | Why
    try:
        who = google.ask_who(code, verifier=_verifier(secret), nonce=_nonce(secret), now=now)
        who = google.Person(who.sub, passwords.parse_email(who.email), who.vouched, who.name)
    except google.GoogleAway:
        who = Why.AWAY
    except google.GoogleRefused as no:
        who = Why.NO_ADDRESS if "address" in str(no) else Why.EXPIRED
    except AppError:
        who = Why.NO_ADDRESS  # one that MarkX cannot write to
    now = _now()
    row = db.scalar(select(GoogleSignIn).where(GoogleSignIn.id == known).with_for_update())
    if row is None or row.status != GoogleSignInStatus.ASKING.value:
        return Standing(State.REFUSED, Why.EXPIRED)  # begun anew meanwhile
    if isinstance(who, Why):
        return _refuse(db, row, who, now)
    try:
        if row.user_id is not None:
            return _connect_here(db, row, who, session, now)
        return _settle(db, row, who, now, open_session)
    except _Changed:
        raise _busy() from None


def _busy() -> AppError:
    return Conflict(
        "google_sign_in_busy", "Something changed at this very moment. Please try again."
    )


def _settle(
    db: DbSession, row: GoogleSignIn, who: google.Person, now: datetime, open_session: OpenSession
) -> Standing:
    """Which account (the rules at the top)."""
    known = db.scalar(select(User.id).where(User.google_sub == who.sub))
    if known is not None:
        user = passwords._lock_user(db, known)
        if user.google_sub != who.sub:
            raise _Changed
        why = _closed(db, user)
        if why is not None:
            return _refuse(db, row, why, now)
        _confirm(db, user, who, now)
        return _open(db, row, user, now, open_session)
    passwords._lock_email(db, who.email)
    there = db.scalar(select(User.id).where(User.email == who.email))
    if there is not None:
        user = passwords._lock_user(db, there, new_address=True)
        if user.email != who.email:
            raise _Changed
        if who.vouched and user.email_confirmed_at is not None:
            why = _closed(db, user) or (Why.OTHER_GOOGLE if user.google_sub is not None else None)
            if why is not None:
                return _refuse(db, row, why, now)
            _attach(db, user, who, now)
            return _open(db, row, user, now, open_session)
    row.status = (
        GoogleSignInStatus.CHOOSING if there is None else GoogleSignInStatus.OLD_WAY
    ).value
    row.google_sub, row.email, row.vouched = who.sub, who.email, who.vouched
    row.name = " ".join(who.name.split())[:MAX_NAME_LENGTH] if who.name else None
    db.flush()
    return _asks(row)


def _asks(row: GoogleSignIn) -> Standing:
    return Standing(State(row.status), email=row.email, next=row.next)


def _closed(db: DbSession, user: User) -> Why | None:
    if user.status != UserStatus.ACTIVE:
        return Why.BLOCKED
    return Why.STAFF if service.active_staff_for(db, user.id) is not None else None


def _confirm(db: DbSession, user: User, who: google.Person, now: datetime) -> None:
    """The address of this account, which Google itself vouches for, is its owner's: confirmed, as
    with the link that MarkX emails."""
    if not who.vouched or user.email != who.email or user.email_confirmed_at is not None:
        return
    user.email_confirmed_at, user.new_email, user.new_email_asked_at = now, None, None
    db.flush()
    audit.record_by(
        db, Actor(type="user", user_id=user.id), "account.email_confirmed", "user", user.id,
        after={"email": passwords.mask_email(who.email), "confirmed_by": "google"},
    )  # fmt: skip


def _attach(db: DbSession, user: User, who: google.Person, now: datetime) -> None:
    """The account's row is locked, and has no Google account."""
    try:
        with db.begin_nested():
            user.google_sub, user.google_email, user.google_linked_at = who.sub, who.email, now
            db.flush()
    except IntegrityError:
        db.refresh(user)
        raise _Changed from None
    audit.record_by(
        db, Actor(type="user", user_id=user.id), "google.linked", "user", user.id,
        after={"email": passwords.mask_email(who.email)},
    )  # fmt: skip
    security.tell(db, user, security.GOOGLE_CONNECTED)
    _confirm(db, user, who, now)


def _open(
    db: DbSession, row: GoogleSignIn, user: User, now: datetime, open_session: OpenSession,
    *, is_new_account: bool = False,
) -> Standing:  # fmt: skip
    _finish(row, GoogleSignInStatus.DONE, now)
    audit.record_by(db, Actor(type="user", user_id=user.id), "auth.google_sign_in", "user", user.id)
    open_session(user, is_new_account)
    db.flush()
    return Standing(State.SIGNED_IN, user=user, is_new_account=is_new_account, next=row.next)


def _connect_here(
    db: DbSession, row: GoogleSignIn, who: google.Person, session: Session | None, now: datetime
) -> Standing:
    """Begun on the account page: for that account alone, and only in the very session."""
    if session is None or session.id != row.session_id or session.user_id != row.user_id:
        return _refuse(db, row, Why.SIGNED_OUT, now)
    user = passwords._lock_user(db, session.user_id, new_address=True)
    why = _may_not_have(db, user, who, now)
    if why is not None:
        return _refuse(db, row, why, now)
    if user.google_sub is None:
        _attach(db, user, who, now)
    _finish(row, GoogleSignInStatus.DONE, now)
    db.flush()
    return Standing(State.CONNECTED, user=user)


def _may_not_have(db: DbSession, user: User, who: google.Person, now: datetime) -> Why | None:
    closed = _closed(db, user)
    if closed is not None:
        return closed
    if user.google_sub is not None:
        return None if user.google_sub == who.sub else Why.OTHER_GOOGLE
    if db.scalar(select(User.id).where(User.google_sub == who.sub)) is not None:
        return Why.IN_USE
    if recovery_codes.telegram_blocked_until(db, user.id, now) is not None:
        return Why.RECENTLY_RECOVERED
    return None


# -- 3. the person's choice ----------------------------------------------------------------


def _waits(db: DbSession, secret: str | None, now: datetime) -> GoogleSignIn | None:
    if not secret:
        return None
    return db.scalar(
        select(GoogleSignIn)
        .where(
            GoogleSignIn.browser_hash == _browser_hash(secret),
            GoogleSignIn.status.in_(
                (GoogleSignInStatus.CHOOSING.value, GoogleSignInStatus.OLD_WAY.value)
            ),
            GoogleSignIn.expires_at > now,
        )
        .with_for_update()
    )


def standing(db: DbSession, secret: str | None) -> Standing:
    """For a page that was opened again while the person chooses."""
    row = _waits(db, secret, _now()) if available(db) else None
    return _asks(row) if row is not None else Standing(State.NONE)


def waiting(db: DbSession, secret: str | None) -> GoogleSignIn:
    require_available(db)
    row = _waits(db, secret, _now())
    if row is None:
        raise Conflict(
            "google_choice_not_waiting",
            "No sign-in with Google waits for your choice in this browser. Begin again with "
            "“Continue with Google”.",
        )
    return row


def create(
    db: DbSession, secret: str | None, *, rules_seen: dict[str, int] | None,
    open_session: OpenSession,
) -> Standing:  # fmt: skip
    """ "Create a new account" (F-35). Looked at again now: somebody may have made one meanwhile."""
    row, now = waiting(db, secret), _now()
    who = _said(row)
    passwords._lock_email(db, who.email)
    if (
        row.status != GoogleSignInStatus.CHOOSING.value
        or db.scalar(
            select(User.id).where((User.email == who.email) | (User.google_sub == who.sub))
        )
        is not None
    ):
        return _again(db, row, who, now, open_session)
    user = User(
        id=uuid7(), email=who.email, email_confirmed_at=now if who.vouched else None,
        google_sub=who.sub, google_email=who.email, google_linked_at=now, name=who.name,
        language=row.language,
    )  # fmt: skip
    try:
        with db.begin_nested():
            db.add(user)
            db.flush()
    except IntegrityError:
        raise _busy() from None
    audit.record_by(
        db, Actor(type="user", user_id=user.id), "account.created", "user", user.id,
        after={"method": "google", "email": passwords.mask_email(who.email)},
    )  # fmt: skip
    rules.registered(db, user, rules_seen)
    return _open(db, row, user, now, open_session, is_new_account=True)


def _again(
    db: DbSession, row: GoogleSignIn, who: google.Person, now: datetime, open_session: OpenSession
) -> Standing:
    try:
        return _settle(db, row, who, now, open_session)
    except _Changed:
        raise _busy() from None


def _said(row: GoogleSignIn) -> google.Person:
    assert row.google_sub is not None
    assert row.email is not None
    return google.Person(row.google_sub, row.email, bool(row.vouched), row.name)


def connect_to(db: DbSession, row: GoogleSignIn, user: User) -> Why | None:
    """Signed in with the password in this very request: Google is connected to that account.
    Returns why not; the person is signed in all the same."""
    now, who = _now(), _said(row)
    user = passwords._lock_user(db, user.id, new_address=True)
    why = _may_not_have(db, user, who, now)
    if why is None and user.google_sub is None:
        try:
            _attach(db, user, who, now)
        except _Changed:
            raise _busy() from None
    _finish(row, GoogleSignInStatus.DONE if why is None else GoogleSignInStatus.REFUSED, now)
    db.flush()
    return why


# -- on the account page -------------------------------------------------------------------


def another_way_stays(db: DbSession, user: User) -> bool:
    """Whether the person still gets in without Google: with a password, or with their Telegram."""
    return (user.email is not None and user.password_hash is not None) or (
        user.bound_telegram_id is not None
        and telegram_sign_in.available()
        and not recovery_codes.telegram_removal_waits(db, user.id)
    )


def take_off(db: DbSession, user: User, session: Session, actor: Actor) -> User:
    """Google opens this account no more. The sessions that it opened end, all but this one."""
    passwords._require_customer_session(session)
    user, now = passwords._lock_user(db, user.id, new_address=True), _now()
    if user.google_sub is None:
        raise Conflict("google_none", "Your account has no Google account.")
    if not another_way_stays(db, user):
        raise Conflict(
            "google_is_the_only_way",
            "Google is the only way into your account. Choose a password, or connect Telegram, "
            "first.",
        )
    passwords.refuse_unproved(user, session, now)
    user.google_sub = user.google_email = user.google_linked_at = None
    db.execute(
        update(Session)
        .where(
            Session.user_id == user.id, Session.id != session.id, Session.revoked_at.is_(None),
            Session.sign_in_method == SignInMethod.GOOGLE.value,
        )
        .values(revoked_at=now)
        .execution_options(synchronize_session=False)
    )  # fmt: skip
    db.flush()
    audit.record_by(db, actor, "google.unlinked", "user", user.id)
    security.tell(db, user, security.GOOGLE_TAKEN_OFF)
    return user


def clear(db: DbSession, now: datetime) -> int:
    """What nobody finished, and what is over: nothing of it is of use a day later."""
    gone = db.execute(delete(GoogleSignIn).where(GoogleSignIn.expires_at < now - timedelta(days=1)))
    return int(getattr(gone, "rowcount", 0) or 0)
