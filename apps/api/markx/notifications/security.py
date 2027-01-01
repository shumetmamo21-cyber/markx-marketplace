"""Telling an account's owner that something about its sign-in changed (the
founder's request of 23 December 2026, D-130).

`tell` writes the message in MarkX, in the transaction of the change; the
worker carries it to the person's Telegram in words of its own
(`texts.TELEGRAM_TEXTS`). All of them except a new sign-in also go by email,
where this server sends email (D-122): to an address its owner has confirmed.
Only the warning that MarkX staff made a recovery code also goes to an
address nobody has confirmed yet, because whoever reads that mailbox may be
the only one who can still stop it. Each message says what to do if it was
not them. An email names nobody and nothing about orders.

**The emails are few** (a personal mailbox may send few a day, D-122): notices
have a part of the day's total of their own (`email.daily_notices`), so that
they never use up the links of people who are locked out, and one account
gets at most `NOTICES_PER_ACCOUNT_PER_DAY`; what more happens there that day
is told in MarkX and in Telegram. A warning about a recovery code is held only
by the day's total: staff make few.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from markx.accounts.models import User, UserStatus
from markx.core import settings_store as settings
from markx.core.config import get_config
from markx.core.db import session_scope
from markx.notifications import email, email_texts
from markx.notifications import service as notifications
from markx.notifications.models import EmailPurpose, EmailStatus, Outbox

logger = logging.getLogger("markx.notifications.security")

TOPIC_NOTICE = "email.notice"

NEW_SIGN_IN = "auth.new_sign_in"
TELEGRAM_CONNECTED = "auth.telegram_connected"
GOOGLE_CONNECTED = "auth.google_connected"  # D-205
GOOGLE_TAKEN_OFF = "auth.google_taken_off"
EMAIL_ADDED = "auth.email_added"
EMAIL_CORRECTED = "auth.email_corrected"
PASSWORD_CHANGED = "auth.password_changed"  # noqa: S105 (a template's name)
RECOVERY_CODE_ISSUED = "auth.recovery_code_issued"
# Where a shop's buyers pay it (D-132): told to the shop's owner like these.
PAYMENT_DETAILS_CHANGED = "seller.payment_details_changed"
# A Telegram account taken off for good (D-135). Asked of staff: told in MarkX
# and in Telegram, because no email reaches the owner then. Started: its email has the
# link that calls it back and is sent by `accounts.telegram_removal`.
TELEGRAM_REMOVAL_ASKED = "auth.telegram_removal_asked"
TELEGRAM_REMOVAL_STARTED = "auth.telegram_removal_started"
TELEGRAM_REMOVAL_CALLED_BACK = "auth.telegram_removal_called_back"
TELEGRAM_REMOVAL_REFUSED = "auth.telegram_removal_refused"
TELEGRAM_REMOVED = "auth.telegram_removed"
# Somebody asked to delete the account, or called that back (D-204).
DELETION_ASKED = "auth.deletion_asked"
DELETION_CALLED_BACK = "auth.deletion_called_back"

# A staff member's own staff password and authenticator (D-151).
STAFF_PASSWORD_CHANGED = "auth.staff_password_changed"  # noqa: S105 (a template's name)
STAFF_AUTHENTICATOR_CHANGED = "auth.staff_authenticator_changed"
STAFF_AUTHENTICATOR_LINK = "auth.staff_authenticator_link"

# What also goes by email, and what it counts as.
EMAILED: dict[str, EmailPurpose] = {
    TELEGRAM_CONNECTED: EmailPurpose.NOTICE,
    GOOGLE_CONNECTED: EmailPurpose.NOTICE,
    GOOGLE_TAKEN_OFF: EmailPurpose.NOTICE,
    EMAIL_ADDED: EmailPurpose.NOTICE,
    EMAIL_CORRECTED: EmailPurpose.NOTICE,
    PASSWORD_CHANGED: EmailPurpose.NOTICE,
    RECOVERY_CODE_ISSUED: EmailPurpose.WARNING,
    PAYMENT_DETAILS_CHANGED: EmailPurpose.NOTICE,
    TELEGRAM_REMOVAL_CALLED_BACK: EmailPurpose.NOTICE,
    TELEGRAM_REMOVED: EmailPurpose.NOTICE,
    DELETION_ASKED: EmailPurpose.NOTICE,
    DELETION_CALLED_BACK: EmailPurpose.NOTICE,
    STAFF_PASSWORD_CHANGED: EmailPurpose.NOTICE,
    STAFF_AUTHENTICATOR_CHANGED: EmailPurpose.NOTICE,
    STAFF_AUTHENTICATOR_LINK: EmailPurpose.NOTICE,
}
# How long the worker keeps trying: a late notice still helps.
GIVE_UP = timedelta(hours=24)


def tell(db: Session, user: User, template: str, params: dict[str, Any] | None = None) -> None:
    """Tell the account's owner, in MarkX, in Telegram and by email."""
    notifications.notify(db, user.id, template, params)
    if template in EMAILED and get_config().email_on:
        _leave(db, user.id, template, datetime.now(UTC))


def _leave(
    db: Session,
    user_id: uuid.UUID,
    template: str,
    happened_at: datetime,
    *,
    deferred: int = 0,
    run_after: datetime | None = None,
) -> None:
    """One message for the worker. It names the account, never its address."""
    payload = {
        "user_id": str(user_id),
        "template": template,
        "happened_at": happened_at.isoformat(),
        "deferred": deferred,
    }
    notifications.enqueue(db, TOPIC_NOTICE, payload, run_after=run_after)


def _address(user: User | None, template: str) -> str | None:
    if user is None or user.status != UserStatus.ACTIVE:
        return None
    if template != RECOVERY_CODE_ISSUED and user.email_confirmed_at is None:
        return None
    return user.email


def handle(db: Session, row: Outbox) -> None:
    """The worker's handler for `email.notice`: one event, at most one email."""
    template = str(row.payload["template"])
    user_id = uuid.UUID(row.payload["user_id"])
    happened_at = datetime.fromisoformat(row.payload["happened_at"])
    deferred = int(row.payload.get("deferred", 0))
    if not get_config().email_on or template not in EMAILED:
        return
    now = datetime.now(UTC)

    def later(when: datetime, why: str, *, deferred: int = deferred) -> None:
        if when - happened_at > GIVE_UP:
            logger.warning("security notice not emailed", extra={"why": why})
            return
        _leave(db, user_id, template, happened_at, deferred=deferred, run_after=when)

    wait = email.pause(db, now)
    if wait is not None:
        later(wait.until, "paused")
        return
    # The record is committed before the mail server is called (D-122).
    with session_scope() as side:
        user = side.get(User, user_id)
        address = _address(user, template)
        if user is None or address is None:
            return
        record = email.reserve(
            side, purpose=EMAILED[template], address=address, user_id=user_id, now=now
        )
        if not isinstance(record, email.NoRoom):
            record_id = record.id
            message = email_texts.notice_email(
                to=address,
                language=user.language,
                template=template,
                contact=settings.get_text(side, "support.contact"),
                origin=get_config().public_origin,
            )
    if isinstance(record, email.NoRoom):
        if record is email.NoRoom.TOTAL:
            later(now + timedelta(hours=1), "total_reached")
        else:
            logger.info("security notice not emailed", extra={"why": "account_share_used"})
        return
    try:
        email.send_reserved(record_id, email.get_email_sender(), message)
    except email.EmailSendError as exc:
        if exc.status is not EmailStatus.FAILED:
            return  # it may have gone out: never a second one
        again = email.when_again(db, exc.code, deferred)
        if again is not None:
            later(again.when, exc.code.value, deferred=again.deferred)
