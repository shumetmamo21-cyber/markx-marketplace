"""Where staff recovery codes stand, for every way of signing in (D-119; the
fix of the outside review's D2, rule 2a of D-101).

A code MarkX staff make for someone who forgot their password works only
after a waiting period (`auth.recovery_wait_hours`, PROVISIONAL P-119-19).
Meanwhile:

* the account shows a warning (`pending`, read by `GET /me`), and the owner
  can cancel the request (`cancel_by_owner`);
* the owner signing in, in any way, cancels it (`cancel_on_sign_in`): who
  can sign in does not need a code;
* once a code is used, the account connects no Telegram account for
  `auth.recovery_telegram_block_days` (P-119-20, `telegram_blocked_until`),
  so a person who got in through staff cannot bind their own Telegram to
  the account for good (D-101 rule 2a) before the owner can notice.

The links MarkX emails for "Forgot password?" (D-122, `email_links`) follow
the same rules here: a new password, however it is chosen, ends every open
one (`revoke_reset_links`), and after one is used the account connects no
Telegram account for `auth.email_reset_telegram_block_days`.

Kept apart from `passwords` so that every sign-in (SMS codes, Telegram, the
Mini App) can use it without importing the password code. Nothing here
makes or checks a code or a link: `passwords` and `email_links` do.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.orm import Session

from markx.accounts.models import (
    AccountRecoveryCode,
    EmailLink,
    EmailLinkPurpose,
    RemovalStatus,
    TelegramRemoval,
)
from markx.audit import service as audit
from markx.audit.service import Actor
from markx.core import settings_store
from markx.notifications import service as notifications


class RevokedReason(StrEnum):
    """Why a code stopped working before it was used."""

    REPLACED = "replaced"  # staff made a newer one
    PASSWORD_CHANGED = "password_changed"  # noqa: S105 (a reason: the owner changed it)
    OWNER_SIGNED_IN = "owner_signed_in"  # the owner signed in during the wait
    OWNER_CANCELLED = "owner_cancelled"  # the owner pressed "Cancel"
    REJECTED = "rejected"  # a second member of staff did not approve it
    RULES_CHANGED = "rules_changed"  # made before these rules (migration 0032)


@dataclass(frozen=True, slots=True)
class PendingRecovery:
    """A staff recovery request the account's owner is warned about."""

    requested_at: datetime
    usable_from: datetime
    expires_at: datetime


def _open(user_id: uuid.UUID) -> list[ColumnElement[bool]]:
    return [
        AccountRecoveryCode.user_id == user_id,
        AccountRecoveryCode.used_at.is_(None),
        AccountRecoveryCode.revoked_at.is_(None),
    ]


def open_code(db: Session, user_id: uuid.UUID, *, lock: bool = False) -> AccountRecoveryCode | None:
    """The account's one open code (used, revoked or not), if any."""
    query = select(AccountRecoveryCode).where(*_open(user_id))
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return db.scalar(query)


def revoke_open(
    db: Session,
    user_id: uuid.UUID,
    now: datetime,
    reason: RevokedReason,
    *,
    only_unexpired: bool = False,
) -> list[uuid.UUID]:
    """Stop the account's open code. Returns the ids stopped (none or one)."""
    conditions = _open(user_id)
    if only_unexpired:
        conditions.append(AccountRecoveryCode.expires_at > now)
    revoked = db.scalars(
        update(AccountRecoveryCode)
        .where(*conditions)
        .values(revoked_at=now, revoked_reason=reason.value)
        .returning(AccountRecoveryCode.id)
        .execution_options(synchronize_session=False)
    ).all()
    return list(revoked)


def _cancel(
    db: Session, user_id: uuid.UUID, now: datetime, actor: Actor, reason: RevokedReason
) -> bool:
    # An expired code needs no cancelling, and nobody is told about it.
    ids = revoke_open(db, user_id, now, reason, only_unexpired=True)
    if not ids:
        return False
    audit.record_by(
        db, actor, "account.recovery_cancelled", "user", user_id,
        after={"reason": reason.value, "code_ids": [str(i) for i in ids]},
    )  # fmt: skip
    notifications.notify(db, user_id, "auth.recovery_cancelled")
    return True


def cancel_on_sign_in(db: Session, user_id: uuid.UUID, now: datetime, actor: Actor) -> bool:
    """The owner signed in: a recovery request is not needed (D-119, D2).
    Called by every successful sign-in except the use of the code itself."""
    return _cancel(db, user_id, now, actor, RevokedReason.OWNER_SIGNED_IN)


def cancel_by_owner(db: Session, user_id: uuid.UUID, now: datetime, actor: Actor) -> bool:
    """The owner pressed "Cancel" on the warning."""
    return _cancel(db, user_id, now, actor, RevokedReason.OWNER_CANCELLED)


def pending(db: Session, user_id: uuid.UUID, now: datetime) -> PendingRecovery | None:
    """The request the owner is warned about: open and not yet expired."""
    row = db.scalar(
        select(AccountRecoveryCode).where(*_open(user_id), AccountRecoveryCode.expires_at > now)
    )
    if row is None:
        return None
    return PendingRecovery(
        requested_at=row.created_at, usable_from=row.usable_from, expires_at=row.expires_at
    )


def revoke_reset_links(db: Session, user_id: uuid.UUID, now: datetime) -> int:
    """End every "Forgot password?" link MarkX emailed that is still open
    (D-122): called whenever the account gets a new password, and when its
    owner signs out everywhere. The caller holds the account's row, as the
    worker does while it makes a link: so no link slips in between. A Telegram
    account that somebody asked staff to take off for good (D-135) stays then:
    who asked may have been the one that the new password shuts out."""
    end_removal_for_staff(db, user_id, now, Actor(type="user", user_id=user_id), "new_password")
    ended = db.scalars(
        update(EmailLink)
        .where(
            EmailLink.user_id == user_id,
            EmailLink.purpose == EmailLinkPurpose.RESET.value,
            EmailLink.used_at.is_(None),
            EmailLink.revoked_at.is_(None),
        )
        .values(revoked_at=now)
        .returning(EmailLink.id)
        .execution_options(synchronize_session=False)
    ).all()
    return len(ended)


def end_removal_for_staff(
    db: Session, user_id: uuid.UUID, now: datetime, actor: Actor, reason: str
) -> int:
    """End a request to take the Telegram account off that staff have not agreed
    to yet (D-135). Nothing had begun, so nothing else changes. The caller holds
    the account's row."""
    ended = db.scalars(
        update(TelegramRemoval)
        .where(
            TelegramRemoval.user_id == user_id,
            TelegramRemoval.status == RemovalStatus.WAITING_FOR_STAFF.value,
        )
        .values(
            status=RemovalStatus.REFUSED.value, ended_at=now, end_reason=reason, telegram_id=None
        )
        .returning(TelegramRemoval.id)
    ).all()
    for removal_id in ended:
        audit.record_by(
            db, actor, "telegram.removal_ended", "user", user_id,
            after={"removal_id": str(removal_id), "reason": reason},
        )  # fmt: skip
    return len(ended)


def telegram_removal_waits(db: Session, user_id: uuid.UUID) -> bool:
    """Whether the account's Telegram account is being taken off for good and can
    still be called back (F-24, D-135, `telegram_removal`): until then neither it
    nor the number that came with it signs in. The caller holds the account's
    row, so nothing begins or ends meanwhile."""
    return (
        db.scalar(
            select(TelegramRemoval.id).where(
                TelegramRemoval.user_id == user_id,
                TelegramRemoval.status == RemovalStatus.WAITING.value,
            )
        )
        is not None
    )


def telegram_blocked_until(db: Session, user_id: uuid.UUID, now: datetime) -> datetime | None:
    """Until when the account may connect no Telegram account, after a
    recovery that did not come through Telegram: with a staff code
    (P-119-20) or a link by email (P-122-9). None when it may."""
    code_used = db.scalar(
        select(func.max(AccountRecoveryCode.used_at)).where(AccountRecoveryCode.user_id == user_id)
    )
    link_used = db.scalar(
        select(func.max(EmailLink.used_at)).where(
            EmailLink.user_id == user_id, EmailLink.purpose == EmailLinkPurpose.RESET.value
        )
    )
    latest: datetime | None = None
    for used, setting in (
        (code_used, "auth.recovery_telegram_block_days"),
        (link_used, "auth.email_reset_telegram_block_days"),
    ):
        if used is None:
            continue
        until = used + timedelta(days=settings_store.get_int(db, setting))
        if until > now and (latest is None or until > latest):
            latest = until
    return latest
