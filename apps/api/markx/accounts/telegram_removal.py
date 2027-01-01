"""Taking a Telegram account off a MarkX account for good (F-24, decided by the
founder on 23 December 2026; D-135; described before in D-130, section 4).

"Disconnect Telegram" only stops messages: the Telegram account stays the one
that the MarkX account belongs to, and can sign in again (D-101, rule 2a). This
is the way out for an owner whose account has a Telegram account that is not
theirs, or not theirs any more.

**The owner asks** (`ask`), signed in, and types the account's password. The
account keeps an email address and a password: its way in afterwards.

* With a *confirmed* address, where this server sends email: it begins at once.
* Otherwise nothing begins until two members of staff agree. One checks an order
  with the person, as the recovery tool does (`check`); another approves
  (`approve`). Until then everything stays as it was.

The address and the password must have stood for some days
(`auth.email_reset_telegram_block_days`): whoever held the owner's phone for a few
minutes could otherwise add an address of their own and keep the owner out for good.
While a request waits for staff, whoever has that Telegram account is still signed
in: so it ends only when somebody shows that they are not only that, with the
password (`withdraw`, a password changed with the old one), a link by email or a
staff code; by staff; or after `STAFF_WAIT`. The owner is told each time.

**It begins** (`_begin`): signing in with that Telegram account, and with the
phone number that came with it, stops; its messages stop; every other sign-in
ends. The owner is told in MarkX and by email; whoever has that Telegram account
is told there (`tell_there`), what happens and what to do if it was not them.

**For `WAIT` it can be called back** (`call_back`) with the link in the email:
everything is as before then, and every sign-in ends. A member of staff can stop it too
(`stop`), for somebody whose account was taken over by another person. The seven
days begin when the email has gone out; without it nothing is ever cut.

**Then the tie is cut** (`cut_due`, a job): the Telegram account and the phone
number that it had confirmed (PROVISIONAL P-135-2) are taken off, and it is written in the audit log.
The number goes with it because it is the other side's: whoever has it could sign
in to this account by SMS, and could never have an account of their own. The
owner gets a number again by signing in with their own Telegram account. The
database lets a tie be cut only for such a request, and only when its time has
come (migration 0042).

**Never for MarkX staff:** their account is tied to how they sign in to the staff
area. The staff role is switched off first, by a super administrator.
"""

from __future__ import annotations

import logging
import secrets
import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, Select, exists, false, or_, select, update
from sqlalchemy.orm import Session as DbSession
from sqlalchemy.orm import aliased

from markx.accounts import passwords, recovery_codes, service, telegram_link
from markx.accounts.models import (
    KnownBrowser,
    RemovalRoute,
    RemovalStatus,
    Session,
    TelegramRemoval,
    User,
    UserStatus,
)
from markx.audit import service as audit
from markx.audit.service import Actor
from markx.core import ratelimit
from markx.core import settings_store as settings
from markx.core.brand import BRAND
from markx.core.config import get_config
from markx.core.db import session_scope
from markx.core.errors import AppError, Conflict, NotFound, PermissionDenied, ValidationFailed
from markx.core.phone import mask_phone
from markx.core.security import keyed_hash
from markx.notifications import email, email_texts, security
from markx.notifications import service as notifications
from markx.notifications.models import EmailPurpose, EmailStatus, Outbox
from markx.notifications.push import (
    RETRYABLE_PUSH_ERRORS,
    PushSendError,
    PushStatus,
    get_push_sender,
)
from markx.orders.models import Order
from markx.trust.conflict import refuse_conflict

logger = logging.getLogger("markx.accounts.telegram_removal")

# PROVISIONAL (P-135-1, D-135): how long it can be called back.
#   Named by the founder as provisional; THE FOUNDER MUST CONFIRM OR CHANGE IT
#   BEFORE MARKX GOES LIVE.
WAIT = timedelta(days=7)
# PROVISIONAL (P-135-7, D-135): how long a request waits for staff before it ends by
#   itself. THE FOUNDER MUST CONFIRM OR CHANGE IT BEFORE MARKX GOES LIVE.
STAFF_WAIT = timedelta(days=30)
OPEN = (RemovalStatus.WAITING_FOR_STAFF, RemovalStatus.WAITING)
TOPIC_EMAIL = "telegram.removal_email"
TOPIC_THERE = "telegram.removal_there"
ASKED, STARTED, CALLED_BACK, REMOVED = (
    security.TELEGRAM_REMOVAL_ASKED,
    security.TELEGRAM_REMOVAL_STARTED,
    security.TELEGRAM_REMOVAL_CALLED_BACK,
    security.TELEGRAM_REMOVED,
)
PAGE = "keep-telegram"
# Tries of one network address with a link that does not work.
WRONG_LINKS_PER_HOUR = 30


def _now() -> datetime:
    return datetime.now(UTC)


def _token_hash(token: str) -> bytes:
    return keyed_hash("telegram-removal", token)


def _telegram_hash(telegram_id: int) -> bytes:
    return keyed_hash("telegram-removed", str(telegram_id))


def _phone_hash(phone: str) -> bytes:
    return keyed_hash("telegram-removed-phone", phone)


# -- what the rest of MarkX asks ------------------------------------------------------------


def current(db: DbSession, user_id: uuid.UUID) -> TelegramRemoval | None:
    """The account's request that is not over, if any."""
    return db.scalar(
        select(TelegramRemoval).where(
            TelegramRemoval.user_id == user_id, TelegramRemoval.status.in_(OPEN)
        )
    )


def was_theirs(user: User, team: Select[uuid.UUID], phones: Collection[str]) -> ColumnElement[bool]:
    """Whether this person's Telegram account, or one of these numbers of theirs,
    was taken off the account of somebody in the team: then they are no stranger to
    that shop (D-134)."""
    same = []
    if user.bound_telegram_id is not None:
        same.append(TelegramRemoval.telegram_hash == _telegram_hash(user.bound_telegram_id))
    if phones:
        same.append(TelegramRemoval.phone_hash.in_([_phone_hash(one) for one in phones]))
    return exists().where(TelegramRemoval.user_id.in_(team), or_(false(), *same))


@dataclass(frozen=True, slots=True)
class Standing:
    """Where the signed-in person stands with it."""

    has_telegram: bool
    refusal: str | None
    # Until when it has to wait, because the address or the password is new.
    not_before: datetime | None
    by_email: bool
    row: TelegramRemoval | None


def standing(db: DbSession, user: User) -> Standing:
    refusal = None
    if service.active_staff_for(db, user.id) is not None:
        refusal = "staff_account"
    elif user.email is None or user.password_hash is None:
        refusal = "needs_email"
    return Standing(
        has_telegram=user.bound_telegram_id is not None,
        refusal=refusal,
        not_before=_not_before(db, user, _now()),
        by_email=_by_email(db, user),
        row=current(db, user.id),
    )


def _by_email(db: DbSession, user: User) -> bool:
    """A link by email can call it back: as for "Forgot password?" (D-122)."""
    return passwords.email_can_reset(db, user)


# -- the owner --------------------------------------------------------------------------------


def ask(
    db: DbSession, user: User, session: Session, *, password: str | None, actor: Actor
) -> TelegramRemoval:
    passwords._require_customer_session(session)
    # Counted before the password is looked at (D-128).
    ratelimit.hit(
        f"password:change:user:{user.id}",
        passwords.CHANGES_PER_ACCOUNT_PER_HOUR,
        timedelta(hours=1),
    )
    user = passwords._lock_user(db, user.id)
    now = _now()
    if user.bound_telegram_id is None:
        raise Conflict("telegram_none_to_remove", "Your account has no Telegram account.")
    if service.active_staff_for(db, user.id) is not None:
        raise PermissionDenied(
            "staff_account_keeps_telegram",
            f"This is the account of a member of {BRAND} staff. A super administrator switches the "
            "staff role off first.",
        )
    if user.email is None or user.password_hash is None:
        raise Conflict(
            "telegram_removal_needs_email",
            "Add an email address and a password first: without Telegram they are the way into "
            "your account.",
        )
    if current(db, user.id) is not None:
        raise Conflict("telegram_removal_open", "You have asked for this already.")
    if not password:
        raise ValidationFailed(
            "account_password_required", f"Enter the password of your {BRAND} account."
        )
    passwords.prove_current_password(db, user, session, password, now=now)
    until = _not_before(db, user, now)
    if until is not None:
        # Whoever has just chosen a new password, or added an address, may not be
        # the owner, who was told of it and can still stop them with Telegram.
        raise Conflict(
            "telegram_removal_after_recovery",
            "The email address or the password of this account is new. For safety this has to "
            "wait some days.",
            details={"until": until.isoformat()},
        )
    by_email = _by_email(db, user)
    row = TelegramRemoval(
        user_id=user.id,
        telegram_id=user.bound_telegram_id,
        was_connected=user.telegram_id is not None,
        route=(RemovalRoute.EMAIL if by_email else RemovalRoute.STAFF).value,
        status=RemovalStatus.WAITING_FOR_STAFF.value,
        asked_at=now,
        asked_session_id=session.id,
    )
    db.add(row)
    db.flush()
    audit.record_by(
        db, actor, "telegram.removal_asked", "user", user.id,
        after={"removal_id": str(row.id), "route": row.route},
    )  # fmt: skip
    if by_email:
        _begin(db, row, user, actor, now)
    else:
        security.tell(db, user, ASKED)
    return row


def _not_before(db: DbSession, user: User, now: datetime) -> datetime | None:
    """Until when it has to wait after a new password, a recovery, or an address
    that was added, corrected or confirmed."""
    days = timedelta(days=settings.get_int(db, "auth.email_reset_telegram_block_days"))
    moments = [
        at + days for at in (user.password_changed_at, user.email_confirmed_at) if at is not None
    ]
    blocked = recovery_codes.telegram_blocked_until(db, user.id, now)
    if blocked is not None:
        moments.append(blocked)
    until = max(moments, default=now)
    return until if until > now else None


def withdraw(
    db: DbSession, user: User, session: Session, *, password: str | None, actor: Actor
) -> None:
    """The owner takes back a request that staff have not agreed to yet, with the
    password that it was asked with: one chosen since then may be the other side's."""
    passwords._require_customer_session(session)
    ratelimit.hit(
        f"password:change:user:{user.id}",
        passwords.CHANGES_PER_ACCOUNT_PER_HOUR,
        timedelta(hours=1),
    )
    user = passwords._lock_user(db, user.id)
    row = current(db, user.id)
    if row is None or row.status != RemovalStatus.WAITING_FOR_STAFF:
        raise Conflict("telegram_removal_not_waiting", "This request does not wait any more.")
    if not password:
        raise ValidationFailed(
            "account_password_required", f"Enter the password of your {BRAND} account."
        )
    passwords.prove_current_password(db, user, session, password, now=_now())
    if _password_is_newer(user, row):
        raise Conflict(
            "telegram_removal_after_recovery",
            f"The password of this account is new. Contact {BRAND} support.",
        )
    recovery_codes.end_removal_for_staff(db, user.id, _now(), actor, "withdrawn")


def _password_is_newer(user: User, row: TelegramRemoval) -> bool:
    return user.password_changed_at is not None and user.password_changed_at > row.asked_at


def _begin(db: DbSession, row: TelegramRemoval, user: User, actor: Actor, now: datetime) -> None:
    """The caller holds the account's row, then the request's."""
    telegram_link._lock_telegram_account(db, user.bound_telegram_id or 0)
    row.status = RemovalStatus.WAITING.value
    row.started_at = now
    row.cuts_at = now + WAIT
    row.was_connected = user.telegram_id is not None
    user.telegram_id = None
    user.telegram_linked_at = None
    user.telegram_unlinked_at = now
    db.flush()
    telegram_link._revoke_pending(db, user.id, now)
    passwords._end_other_sessions(db, user.id, row.asked_session_id, now)
    recovery_codes.revoke_reset_links(db, user.id, now)
    # A browser that signed in with that Telegram account is not the owner's.
    db.execute(
        update(KnownBrowser)
        .where(KnownBrowser.user_id == user.id)
        .values(last_signed_in_at=datetime.fromtimestamp(0, UTC))
    )
    db.flush()
    audit.record_by(
        db, actor, "telegram.removal_started", "user", user.id,
        after={"removal_id": str(row.id), "cuts_at": row.cuts_at.isoformat()},
    )  # fmt: skip
    notifications.notify(db, user.id, STARTED)
    if row.route == RemovalRoute.EMAIL:
        _leave_email(db, row.id)
    notifications.enqueue(db, TOPIC_THERE, {"removal_id": str(row.id)})


def _not_valid() -> AppError:
    # One answer for every reason: not a link, used, or too late.
    return AppError(
        "telegram_recall_invalid",
        "This link does not work any more: it was used already, or the seven days are over.",
        status_code=400,
    )


def call_back(db: DbSession, *, token: str, ip: str | None) -> None:
    """The link in the email: everything is as before. Nobody has to be signed
    in: whoever reads the mailbox is the owner (D-122)."""
    found = db.scalar(
        select(TelegramRemoval).where(TelegramRemoval.token_hash == _token_hash(token))
    )
    if found is None:
        ratelimit.hit(
            f"telegram:recall:ip:{ip or 'unknown'}", WRONG_LINKS_PER_HOUR, timedelta(hours=1)
        )
        raise _not_valid()
    user, row = _locked(db, found.id)
    if row.status == RemovalStatus.CALLED_BACK and row.ended_by_user_id is None:
        return  # pressed twice: it says so again
    if row.status != RemovalStatus.WAITING:
        raise _not_valid()
    _as_before(db, user, row, Actor(type="user", user_id=user.id, ip=ip), _now(), reason=None)


def _locked(
    db: DbSession, removal_id: uuid.UUID, *, cuts: bool = False
) -> tuple[User, TelegramRemoval]:
    """The account's row, then the request's: the order used everywhere. `cuts`:
    what is a key of the account changes, so it needs the whole row."""
    user_id = db.scalar(select(TelegramRemoval.user_id).where(TelegramRemoval.id == removal_id))
    if user_id is None:
        raise NotFound("telegram_removal_not_found", "That request was not found.")
    user = passwords._lock_user(db, user_id, new_address=cuts)
    row = db.scalar(
        select(TelegramRemoval)
        .where(TelegramRemoval.id == removal_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    assert row is not None
    return user, row


def _as_before(
    db: DbSession, user: User, row: TelegramRemoval, actor: Actor, now: datetime,
    *, reason: str | None,
) -> None:  # fmt: skip
    """Called back while it waited: that Telegram account signs in again, and is
    connected again if it was. Every sign-in ends: whoever asked for this knew
    the password, so the owner chooses a new one."""
    assert user.bound_telegram_id == row.telegram_id
    if row.was_connected:
        user.telegram_id = user.bound_telegram_id
        user.telegram_linked_at = now
        user.telegram_unlinked_at = None
        user.telegram_refused_at = None
    _end(row, RemovalStatus.CALLED_BACK, now, reason=reason)
    service.end_all_sessions(db, user.id)
    db.flush()
    audit.record_by(
        db, actor, "telegram.removal_called_back", "user", user.id,
        after={"removal_id": str(row.id), "reason": reason},
    )  # fmt: skip
    security.tell(db, user, CALLED_BACK)


def _end(
    row: TelegramRemoval, status: RemovalStatus, now: datetime, *, reason: str | None = None
) -> None:
    row.status = status.value
    row.ended_at = now
    row.end_reason = reason
    # Whose it was is not kept once it is over.
    row.telegram_id = None


# -- staff ------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Waiting:
    """A request as staff see it. Never the Telegram account's number."""

    id: uuid.UUID
    user_id: uuid.UUID
    name: str | None
    email: str | None
    # The end of the account's number, so that staff find the account of somebody
    # who knows only their number: the address may be another person's.
    phone_end: str | None
    status: str
    route: str
    asked_at: datetime
    checked_by: str | None
    checked_by_you: bool
    checked_at: datetime | None
    checked_order: str | None
    cuts_at: datetime | None
    # The email with the link that calls it back has not gone out yet.
    waits_for_email: bool
    has_orders: bool
    # A new password was chosen since, with nothing but a sign-in with Telegram:
    # perhaps by whoever has that Telegram account.
    password_is_newer: bool


def for_staff(db: DbSession, actor: Actor) -> list[Waiting]:
    checker = aliased(User, name="checker")
    rows = db.execute(
        select(TelegramRemoval, User, checker.name, Order.code)
        .join(User, User.id == TelegramRemoval.user_id)
        .outerjoin(checker, checker.id == TelegramRemoval.checked_by_user_id)
        .outerjoin(Order, Order.id == TelegramRemoval.checked_order_id)
        .where(TelegramRemoval.status.in_(OPEN))
        .order_by(TelegramRemoval.asked_at)
    ).all()
    for row, *_ in rows:
        audit.record_view(db, actor, "telegram_removal", row.id)
    return [
        Waiting(
            id=row.id, user_id=user.id, name=user.name, email=user.email,
            phone_end=user.phone[-4:] if user.phone else None, status=row.status,
            route=row.route, asked_at=row.asked_at, checked_by=checked_by,
            checked_by_you=row.checked_by_user_id == actor.user_id, checked_at=row.checked_at,
            checked_order=code, cuts_at=row.cuts_at,
            waits_for_email=row.status == RemovalStatus.WAITING
            and row.route == RemovalRoute.EMAIL and row.link_sent_at is None,
            has_orders=passwords._has_orders(db, user.id),
            password_is_newer=_password_is_newer(user, row),
        )
        for row, user, checked_by, code in rows
    ]  # fmt: skip


def _refuse_conflict(db: DbSession, actor: Actor, user: User, action: str) -> None:
    refuse_conflict(
        db, actor, action=action, target_type="user", target_id=user.id,
        seller_ids=[seller_id for seller_id, _ in passwords._shops_of(db, user.id)],
        account_user_id=user.id,
    )  # fmt: skip


def _waiting_for_staff(
    db: DbSession, actor: Actor, removal_id: uuid.UUID, action: str
) -> tuple[User, TelegramRemoval]:
    user, row = _locked(db, removal_id)
    _refuse_conflict(db, actor, user, action)
    if row.status != RemovalStatus.WAITING_FOR_STAFF:
        raise Conflict(
            "telegram_removal_not_waiting", "This request does not wait for staff any more."
        )
    return user, row


def check(
    db: DbSession, actor: Actor, removal_id: uuid.UUID, *, order_code: str, item: str,
    ordered_on: date,
) -> None:  # fmt: skip
    """The first member of staff: the person has named one of the account's own
    orders, an item in it and the day, as for a recovery code (D-119; without
    orders nobody can check it, PROVISIONAL P-135-6)."""
    user, row = _waiting_for_staff(db, actor, removal_id, "telegram.removal_check")
    if not passwords._has_orders(db, user.id):
        raise Conflict(
            "recovery_no_history",
            "This account has no orders, so there is nothing only its owner would know. "
            "Staff cannot do it.",
        )
    order = passwords._matching_order(
        db, user.id,
        passwords.RecoveryCheck(order_code=order_code, item=item, ordered_on=ordered_on),
    )  # fmt: skip
    if order is None:
        with session_scope() as side:
            audit.record_by(side, actor, passwords._CHECK_FAILED, "user", user.id)
        raise Conflict(
            "recovery_details_wrong",
            "Those details do not match this account's orders. Do not go on.",
        )
    row.checked_by_user_id = actor.user_id
    row.checked_at = _now()
    row.checked_order_id = order.id
    db.flush()
    audit.record_by(
        db, actor, "telegram.removal_checked", "user", user.id,
        after={"removal_id": str(row.id), "checked_order": order.code},
    )  # fmt: skip


def approve(db: DbSession, actor: Actor, removal_id: uuid.UUID) -> None:
    """The second member of staff: it begins."""
    user, row = _waiting_for_staff(db, actor, removal_id, "telegram.removal_approve")
    if row.checked_by_user_id is None:
        raise Conflict("telegram_removal_unchecked", "Another member of staff checks it first.")
    if row.checked_by_user_id == actor.user_id:
        raise PermissionDenied(
            "telegram_removal_by_someone_else", "Another member of staff must approve it."
        )
    if user.bound_telegram_id is None or service.active_staff_for(db, user.id) is not None:
        raise Conflict(
            "telegram_removal_not_waiting", "This request does not wait for staff any more."
        )
    row.approved_by_user_id = actor.user_id
    row.approved_at = _now()
    db.flush()
    _begin(db, row, user, actor, row.approved_at)


def stop(db: DbSession, actor: Actor, removal_id: uuid.UUID, *, reason: str) -> None:
    """One member of staff (PROVISIONAL P-135-5) ends it before it is done: refused, or called back for
    whoever could not do it themselves. It only ever keeps what was."""
    user, row = _locked(db, removal_id)
    _refuse_conflict(db, actor, user, "telegram.removal_stop")
    now = _now()
    if row.status == RemovalStatus.WAITING_FOR_STAFF:
        row.ended_by_user_id = actor.user_id
        _end(row, RemovalStatus.REFUSED, now, reason=reason)
        db.flush()
        audit.record_by(
            db, actor, "telegram.removal_refused", "user", user.id,
            after={"removal_id": str(row.id), "reason": reason},
        )  # fmt: skip
        notifications.notify(db, user.id, security.TELEGRAM_REMOVAL_REFUSED)
        return
    if row.status != RemovalStatus.WAITING:
        raise Conflict("telegram_removal_not_waiting", "This request is over already.")
    row.ended_by_user_id = actor.user_id
    _as_before(db, user, row, actor, now, reason=reason)


# -- the end ---------------------------------------------------------------------------------


def cut_due(db: DbSession, now: datetime) -> int:
    """The job: cut every tie whose time has come. Where an email calls it back,
    only once that email has gone out. Never for a blocked account: its Telegram
    account and number could make a new one. What staff never agreed to ends."""
    for user_id in db.scalars(
        select(TelegramRemoval.user_id)
        .where(
            TelegramRemoval.status == RemovalStatus.WAITING_FOR_STAFF,
            TelegramRemoval.asked_at <= now - STAFF_WAIT,
        )
        .order_by(TelegramRemoval.user_id)
        .limit(100)
    ).all():
        passwords._lock_user(db, user_id)
        recovery_codes.end_removal_for_staff(db, user_id, now, Actor.system(), "too_old")
    due = db.scalars(
        select(TelegramRemoval.id)
        .join(User, User.id == TelegramRemoval.user_id)
        .where(
            User.status == UserStatus.ACTIVE,
            TelegramRemoval.status == RemovalStatus.WAITING,
            TelegramRemoval.cuts_at <= now,
            (TelegramRemoval.route == RemovalRoute.STAFF)
            | TelegramRemoval.link_sent_at.is_not(None),
        )
        # As everywhere that locks several accounts: by their id.
        .order_by(TelegramRemoval.user_id)
        .limit(100)
    ).all()
    cut = 0
    for removal_id in due:
        user, row = _locked(db, removal_id, cuts=True)
        if (
            row.status != RemovalStatus.WAITING
            or row.cuts_at is None
            or row.cuts_at > now
            or user.status != UserStatus.ACTIVE
        ):
            continue
        if service.active_staff_for(db, user.id) is not None:
            # Somebody made it a staff account meanwhile.
            _as_before(db, user, row, Actor.system(), now, reason="staff_account")
            continue
        telegram_link._lock_telegram_account(db, user.bound_telegram_id or 0)
        number = user.phone
        row.telegram_hash = _telegram_hash(user.bound_telegram_id or 0)
        row.phone_hash = _phone_hash(number) if number else None
        # The database's own rule looks at the request, which still waits.
        user.bound_telegram_id = None
        user.phone = None
        db.flush()
        _end(row, RemovalStatus.DONE, now)
        db.flush()
        audit.record_by(
            db, Actor.system(), "telegram.removed", "user", user.id,
            before={"phone": mask_phone(number) if number else None},
            after={"removal_id": str(row.id), "phone": None},
        )  # fmt: skip
        security.tell(db, user, REMOVED)
        cut += 1
    return cut


# -- telling both sides --------------------------------------------------------------------------


def _leave_email(
    db: DbSession, removal_id: uuid.UUID, *, deferred: int = 0, run_after: datetime | None = None
) -> None:
    notifications.enqueue(
        db, TOPIC_EMAIL, {"removal_id": str(removal_id), "deferred": deferred}, run_after=run_after
    )


def send_email(db: DbSession, outbox_row: Outbox) -> None:
    """The worker: the email with the link that calls it back. It is tried for
    as long as the request waits, because nothing is cut before it went out."""
    removal_id = uuid.UUID(outbox_row.payload["removal_id"])
    deferred = int(outbox_row.payload.get("deferred", 0))
    now = _now()
    if not get_config().email_on:  # switched off since: nothing is cut without it
        _leave_email(db, removal_id, deferred=deferred, run_after=now + timedelta(hours=6))
        return
    wait = email.pause(db, now)
    if wait is not None:
        _leave_email(db, removal_id, deferred=deferred, run_after=wait.until)
        return
    # Committed before the mail server is called (D-122).
    with session_scope() as side:
        user, row = _locked(side, removal_id)
        if (
            row.status != RemovalStatus.WAITING
            or row.link_sent_at is not None
            or user.status == UserStatus.DELETED
            or user.email is None
            or user.email_confirmed_at is None
        ):
            return
        if user.status != UserStatus.ACTIVE:
            # Blocked: nothing is cut meanwhile, and it goes on once it is not.
            _leave_email(db, removal_id, deferred=deferred, run_after=now + timedelta(hours=6))
            return
        record = email.reserve(
            side, purpose=EmailPurpose.WARNING, address=user.email, user_id=user.id, now=now
        )
        if not isinstance(record, email.NoRoom):
            record_id = record.id
            token = secrets.token_hex(32)
            row.token_hash = _token_hash(token)
            origin = get_config().public_origin
            message = email_texts.removal_email(
                to=user.email, language=user.language, days=WAIT.days,
                links={
                    code: f"{origin}/{code}/{PAGE}#{token}" for code in email_texts.LANGUAGES
                },
                contact=settings.get_text(side, "support.contact"), origin=origin,
            )  # fmt: skip
    if isinstance(record, email.NoRoom):
        _leave_email(db, removal_id, deferred=deferred, run_after=now + timedelta(hours=1))
        return
    try:
        email.send_reserved(record_id, email.get_email_sender(), message)
    except email.EmailSendError as exc:
        if exc.status is EmailStatus.FAILED:
            again = email.when_again(db, exc.code, deferred)
            _leave_email(
                db, removal_id,
                deferred=again.deferred if again is not None else deferred,
                run_after=again.when if again is not None else now + timedelta(hours=6),
            )  # fmt: skip
            return
        # It may have gone out: never a second one, whose link would end the first.
    with session_scope() as side:
        _, row = _locked(side, removal_id)
        if row.status == RemovalStatus.WAITING and row.cuts_at is not None:
            row.link_sent_at = _now()
            row.cuts_at = max(row.cuts_at, row.link_sent_at + WAIT)


def tell_there(db: DbSession, outbox_row: Outbox) -> None:
    """The worker: a message to the Telegram account itself, which MarkX's usual
    messages do not reach any more."""
    row = db.get(TelegramRemoval, uuid.UUID(outbox_row.payload["removal_id"]))
    if row is None or row.telegram_id is None or row.status != RemovalStatus.WAITING:
        return
    sender = get_push_sender()
    user = db.get(User, row.user_id)
    if sender is None or user is None:
        return
    params: dict[str, Any] = {}
    try:
        sender.send(
            telegram_id=row.telegram_id, template="telegram.removal_there", params=params,
            language=user.language, idempotency_key=str(outbox_row.id),
        )  # fmt: skip
    except PushSendError as exc:
        if exc.status is PushStatus.FAILED and exc.code in RETRYABLE_PUSH_ERRORS:
            raise
        # Blocked by its owner, or it may have gone out: not a second time.
        logger.info("removal not told in telegram", extra={"why": exc.code.value})
