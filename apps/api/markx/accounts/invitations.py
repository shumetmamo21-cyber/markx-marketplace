"""Invitation links (F-36, decided by the founder; D-121).

A phone number never connects Telegram to an existing account: Ethiopian
numbers are recycled, and a number is not a person. But until D-127 MarkX
made accounts from a typed number in two places: a shop's team manager added
a team member by number, and a super administrator a member of staff. No
account is made that way any more (`markx.teams.service`); the ones that were
made are still there, and where nobody has ever signed in to one, the person
it was made for gets in with an **invitation link made for them** by whoever
manages that team:

1. **The inviter asks** (`create`): the shop's team manager for a member of
   that shop, a super administrator for a member of staff. MarkX makes a
   random 256-bit token, stores only a keyed hash of it, and answers
   `https://t.me/<bot>?start=iv-<token>`. The inviter gives the link to the
   person, any way they like.
2. **The person opens it in Telegram** (`open_from_telegram`): Telegram, not
   the person, says which Telegram account opened it. The bot asks for the
   phone number with Telegram's own "share my phone number" button. The
   first Telegram account to open a link is the only one that can finish
   it; while it waits, that account may open it again and is asked again.
3. **The person shares their number** (`contact_from_telegram`): only the
   sender's own number, not forwarded. When every rule below holds, that
   Telegram account is connected to the account, which is its own from then
   on (`users.bound_telegram_id`, D-101), and the person signs in to MarkX
   with Telegram as everyone does.

So the link alone opens nothing, and the number alone opens nothing: it
takes both, the link from the inviter and the Telegram account that has the
number the inviter typed.

**The rules, checked when the link is made and again when it is used:**

* The account is active and **nobody has ever signed in to it**, in any
  way: no session ever, no Telegram account ever, no email address. An
  account with a history is never handed over by a link; its owner signs in
  (with its email address and password, then "Connect Telegram").
* **A link conveys only what its maker gave.** A shop's link is for a team
  seat in that shop, still active, in a shop that is not closed; a staff
  link is for an active staff account. Another shop may have added the same
  number: that never stops a link (a stranger's shop, or one that is closed,
  could otherwise keep the person out for good), and when the link is
  accepted **every other shop's seat on the account is switched off**, so
  nobody is handed access that someone else gave to the same number. That
  shop can add the person again, who then has an account of their own. A
  shop's link never reaches a staff account, and no link reaches an account
  that owns a shop.
* The number Telegram confirms is exactly the number of the account.
* The Telegram account has no MarkX account of its own, connected or
  remembered (one Telegram account, one MarkX account: `telegram_link._attach`).
* A link is used at most once, whatever the outcome; a newer link from the
  same shop (or from staff) replaces the older one, and never ends another
  shop's; when one is accepted, every other open link for that account
  ends; a link expires after `auth.invitation_link_hours` (PROVISIONAL
  P-121-1).
* Everything is OFF unless the bot is configured, like signing in with
  Telegram (`telegram_sign_in.available`).

The bot's answers name no account, shop, number or reason. Making a link,
opening one, using one and refusing one are each recorded in the audit log,
never with the token. Until a link is accepted nobody has proved to be the
person it was made for, so opening and refusing are recorded as MarkX's own
doing, with a keyed reference to the Telegram account that tried (never its
id), not as something the invited account did.
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts import telegram_codes, telegram_link, telegram_sign_in
from markx.accounts.models import (
    AccountInvitation,
    AccountInvitationFailure,
    AccountInvitationKind,
    AccountInvitationStatus,
    Session,
    StaffMember,
    TelegramLinkFailure,
    TelegramSignIn,
    TelegramSignInStatus,
    User,
    UserStatus,
)
from markx.audit import service as audit
from markx.audit.service import Actor
from markx.core import ratelimit
from markx.core import settings_store as settings
from markx.core.brand import BRAND, named
from markx.core.errors import Conflict
from markx.core.ids import uuid7
from markx.core.phone import InvalidPhoneNumber, normalize_phone
from markx.core.security import keyed_hash, new_token
from markx.sellers.models import Seller, SellerMember, SellerRole, SellerStatus

logger = logging.getLogger("markx.accounts.invitations")

# The prefix that tells an invitation link from a sign-in link (`si-`, D-101)
# and from a connection link (no prefix, D-093).
PAYLOAD_PREFIX = "iv-"
PAYLOAD = re.compile(r"iv-([A-Za-z0-9_-]{43})")
# PROVISIONAL (P-121-2, D-121): invitation links one person may make in an
# hour, for all the people they add. The same as the team members a shop may
# add in an hour.
#   The engineer's guess; THE FOUNDER MUST CONFIRM OR CHANGE IT BEFORE MARKX
#   GOES LIVE.
LINKS_PER_INVITER_PER_HOUR = 20

# The bot's answers, in both languages because the person has never used
# MarkX. They name no account, shop, phone number or reason.
REPLIES: dict[str, str] = named(
    {
        "share_phone": telegram_codes.both(
            am=(
                "ወደ [[brand:am]] ተጋብዘዋል። ግብዣውን ለመቀበል ከታች ያለውን «📱 ስልክ ቁጥሬን አጋራ» ቁልፍ ይጫኑ፤ ግብዣው የሚሠራው ለተሠራለት "
                "ስልክ ቁጥር ብቻ ነው። ግብዣው ለዚያ ቁጥር የተፈጠረ አዲስ የ[[brand:am]] መለያ ይከፍታል። በኢሜይል አድራሻ የተከፈተ የ[[brand:am]] "
                "መለያ ካለዎት ይህ ሁለተኛ፣ የተለየ መለያ ይሆናል፤ ከዚያ በኋላ ይህ የቴሌግራም መለያ ከመጀመሪያው መለያዎ ጋር ሊገናኝ አይችልም። "
                "ከሱቅ ወይም ከ[[brand:am]] ሰራተኞች ግብዣ ሲጠብቁ ከነበረ ብቻ ይቀጥሉ።"
            ),
            en="You were invited to [[brand]]. To accept, press “📱 Share my phone number” below: the "
            "invitation works only for the phone number it was made for. It opens a new [[brand]] "
            "account made for that number. If you already have [[a brand]] account with an email "
            "address, this will be a second, separate one, and this Telegram account cannot be "
            "connected to your first account afterwards. Only continue if you expected an "
            "invitation from a shop or from [[brand]] staff.",
        ),
        "accepted": telegram_codes.both(
            am="✅ ቴሌግራምዎ ከ[[brand:am]] መለያዎ ጋር ተገናኝቷል። [[brand:am]]ን ይክፈቱና ለመግባት «በቴሌግራም ቀጥል»ን ይጫኑ።",
            en="✅ Your Telegram is now connected to your [[brand]] account. Open [[brand]] and press "
            "“Continue with Telegram” to sign in.",
        ),
        "invalid": telegram_codes.both(
            am=(
                "ይህ የግብዣ ሊንክ አይሠራም፣ ከዚህ በፊት ጥቅም ላይ ውሏል ወይም ጊዜው አልፏል። ግብዣውን አስቀድመው ከተቀበሉ [[brand:am]]ን "
                "ይክፈቱና «በቴሌግራም ቀጥል»ን ይጫኑ። ካልተቀበሉ የጋበዘዎትን ሰው አዲስ ሊንክ ይጠይቁ።"
            ),
            en="This invitation link is not valid, was already used or has expired. If you have "
            "already accepted it, open [[brand]] and press “Continue with Telegram”. Otherwise ask "
            "whoever invited you for a new one.",
        ),
        "refused": telegram_codes.both(
            am=(
                "ይህን ግብዣ በዚህ የቴሌግራም መለያ መቀበል አልተቻለም። የሚሠራው ለተሠራለት ስልክ ቁጥር ብቻ እና እስካሁን የ[[brand:am]] መለያ "
                "ለሌለው ሰው ብቻ ነው። የጋበዘዎትን ሰው አዲስ ሊንክ ይጠይቁ፣ ወይም የ[[brand:am]] ድጋፍን ያነጋግሩ።"
            ),
            en="This invitation could not be accepted with this Telegram account. It works only for "
            "the phone number it was made for, and only for someone who has no [[brand]] account "
            "yet. Ask whoever invited you for a new link, or contact [[brand]] support.",
        ),
    }
)


@dataclass(frozen=True, slots=True)
class Made:
    """A new invitation link. The link exists only in this answer."""

    link: str
    expires_at: datetime


def _now() -> datetime:
    return datetime.now(UTC)


def token_hash(token: str) -> bytes:
    """A keyed hash: a copy of the table alone cannot be turned into links."""
    return keyed_hash("account-invitation", token)


def _reply(chat_id: int, key: str, markup: dict[str, Any] | None = None) -> dict[str, Any]:
    return telegram_link.WebhookReply.message(chat_id, REPLIES[key], reply_markup=markup)


# -- the rules ---------------------------------------------------------------------------------


def never_signed_in_to(db: DbSession, user: User) -> bool:
    """Nobody has ever signed in to this account, in any way: it has had no
    session, no Telegram account and no email address. Every sign-in makes a
    session and sets `last_seen_at` (`service.start_session`)."""
    if (
        user.last_seen_at is not None
        or user.telegram_id is not None
        or user.bound_telegram_id is not None
        or user.email is not None
        or user.password_hash is not None
        or user.google_sub is not None
    ):
        return False
    return db.scalar(select(Session.id).where(Session.user_id == user.id).limit(1)) is None


def _problem(
    db: DbSession, user: User, kind: AccountInvitationKind, seller_id: uuid.UUID | None
) -> AccountInvitationFailure | None:
    """Why a link of this kind cannot be made for, or used on, this account
    now; None when it can. Read with the account's row locked."""
    if user.status != UserStatus.ACTIVE:
        return AccountInvitationFailure.ACCOUNT_INACTIVE
    if not never_signed_in_to(db, user):
        return AccountInvitationFailure.ACCOUNT_IN_USE
    # Any staff account, switched off or not: it can be switched on again.
    # Read again from the database: the caller may have loaded it before the
    # account's row was locked.
    staff = db.scalar(
        select(StaffMember)
        .where(StaffMember.user_id == user.id)
        .execution_options(populate_existing=True)
    )
    seats = list(
        db.execute(
            select(SellerMember.seller_id, SellerMember.role, Seller.status)
            .join(Seller, Seller.id == SellerMember.seller_id)
            .where(SellerMember.user_id == user.id, SellerMember.is_active)
        )
    )
    if any(seat.role == SellerRole.OWNER for seat in seats):
        # A shop always has its owner, whose account nobody else gives away.
        # (An application is sent by someone signed in, so such an account
        # can only have been made by hand.)
        return AccountInvitationFailure.OTHER_ACCESS
    if kind == AccountInvitationKind.STAFF:
        if staff is None or not staff.is_active:
            return AccountInvitationFailure.ACCESS_REMOVED
        return None
    mine = next((seat for seat in seats if seat.seller_id == seller_id), None)
    if mine is None or mine.status == SellerStatus.CLOSED:
        return AccountInvitationFailure.ACCESS_REMOVED
    if staff is not None:
        return AccountInvitationFailure.OTHER_ACCESS
    # Seats in other shops never stop a link: `_accept` switches them off.
    return None


def can_invite(
    db: DbSession,
    user: User,
    kind: AccountInvitationKind,
    seller_id: uuid.UUID | None = None,
) -> bool:
    """Whether a link can be made for this account now: what the team page
    and the staff page show (D-072). Never true for an account anyone has
    signed in to."""
    return telegram_sign_in.available() and _problem(db, user, kind, seller_id) is None


def _not_available() -> Conflict:
    # One answer for every reason: whether a number already uses MarkX, or
    # has access someone else gave, is not the inviter's business.
    return Conflict(
        "invitation_not_available",
        "An invitation link cannot be made for this person. A link is only for someone who "
        f"was added by phone number and has never signed in to {BRAND}. Anyone else signs in "
        "to their own account.",
    )


# -- 1. the inviter asks -----------------------------------------------------------------------


def _revoke_open(
    db: DbSession, user_id: uuid.UUID, now: datetime, *only: ColumnElement[bool]
) -> None:
    """End the account's open links (those that match `only`)."""
    db.execute(
        update(AccountInvitation)
        .where(
            AccountInvitation.user_id == user_id,
            AccountInvitation.status.in_(
                (AccountInvitationStatus.PENDING, AccountInvitationStatus.OPENED)
            ),
            *only,
        )
        .values(status=AccountInvitationStatus.REVOKED, finished_at=now)
        .execution_options(synchronize_session=False)
    )


def create(
    db: DbSession,
    actor: Actor,
    *,
    user_id: uuid.UUID,
    kind: AccountInvitationKind,
    seller_id: uuid.UUID | None = None,
) -> Made:
    """A new one-time invitation link for the account `user_id`. The caller
    has checked that `actor` may invite this person (the shop's team manager
    for a member of that shop; a super administrator for a member of staff).
    An earlier link from the same shop, or from staff, stops working; another
    shop's link does not: nobody else's link can keep a person out.

    With `Actor.system()` the link is made by hand, from a Python prompt on
    the server, exactly as MarkX's first staff account is made there
    (docs/DEPLOYMENT.md): for a first staff account made by number when
    nobody can sign in yet to make its link. Every rule is the same."""
    telegram_sign_in.require_available()
    if actor.user_id is not None:
        ratelimit.hit(
            f"invitation:by:{actor.user_id}", LINKS_PER_INVITER_PER_HOUR, timedelta(hours=1)
        )
    user = telegram_link._lock_user(db, user_id)
    now = _now()
    if _problem(db, user, kind, seller_id) is not None:
        raise _not_available()
    _revoke_open(
        db, user.id, now,
        AccountInvitation.kind == kind.value,
        AccountInvitation.seller_id.is_not_distinct_from(seller_id),
    )  # fmt: skip
    token = new_token()
    expires_at = now + timedelta(hours=settings.get_int(db, "auth.invitation_link_hours"))
    row = AccountInvitation(
        id=uuid7(),
        user_id=user.id,
        kind=kind.value,
        seller_id=seller_id,
        created_by_user_id=actor.user_id,
        token_hash=token_hash(token),
        created_at=now,
        expires_at=expires_at,
    )
    db.add(row)
    db.flush()
    audit.record_by(
        db, actor, "account.invitation_created", "user", user.id,
        after={
            "invitation_id": str(row.id),
            "kind": kind.value,
            "seller_id": str(seller_id) if seller_id is not None else None,
            "expires_at": expires_at.isoformat(),
        },
    )  # fmt: skip
    logger.info("invitation link made", extra={"outcome": kind.value})
    return Made(
        link=f"https://t.me/{telegram_link.bot_username()}?start={PAYLOAD_PREFIX}{token}",
        expires_at=expires_at,
    )


# -- 2. and 3. what Telegram tells the bot -----------------------------------------------------


def open_from_telegram(db: DbSession, token: str, telegram_id: int) -> dict[str, Any] | None:
    """`/start iv-<token>` from `telegram_id`. Returns the bot's answer, or
    None when the Telegram account is past its hourly limit (shared with
    sign-in attempts; nothing is answered)."""
    if telegram_sign_in._limited(telegram_id):
        return None
    now = _now()
    row = db.scalar(
        select(AccountInvitation)
        .where(AccountInvitation.token_hash == token_hash(token))
        .with_for_update()
    )
    # The first Telegram account to open a link is the only one that can
    # finish it: a link passed on after being opened is of no use. That
    # account may open it again while it waits (the bot's answer with the
    # button was lost on the way, or another keyboard took its place): it is
    # asked for the number again, and nothing else changes. Unlike a sign-in
    # on the website, the person cannot start again alone.
    opened_by_this_account = (
        row is not None
        and row.status == AccountInvitationStatus.OPENED
        and row.telegram_id == telegram_id
    )
    if (
        row is None
        or not (row.status == AccountInvitationStatus.PENDING or opened_by_this_account)
        or row.expires_at <= now
        or not telegram_sign_in.available()
    ):
        logger.info("invitation link refused", extra={"outcome": "invalid"})
        return _reply(telegram_id, "invalid", telegram_sign_in._REMOVE_KEYBOARD)
    row.status = AccountInvitationStatus.OPENED
    row.telegram_id = telegram_id
    # The number answers whatever this Telegram account opened last.
    row.opened_at = now
    db.flush()
    if not opened_by_this_account:
        audit.record_by(
            db, Actor.system(), "account.invitation_opened", "user", row.user_id,
            after={
                "invitation_id": str(row.id),
                "telegram_ref": telegram_link._telegram_ref(telegram_id),
            },
        )  # fmt: skip
    logger.info(
        "invitation link opened",
        extra={"outcome": "opened_again" if opened_by_this_account else "opened"},
    )
    return _reply(telegram_id, "share_phone", telegram_sign_in._ASK_FOR_PHONE)


def contact_from_telegram(
    db: DbSession, message: dict[str, Any], telegram_id: int
) -> tuple[bool, dict[str, Any] | None]:
    """A shared contact from `telegram_id` in its private chat with the bot.

    Returns `(False, None)` when the number is not for an invitation: the
    contact is then for a website sign-in (D-101). Otherwise `(True,
    answer)`, where the answer is None past the hourly limit."""
    now = _now()
    waiting = db.execute(
        select(AccountInvitation.id, AccountInvitation.user_id, AccountInvitation.opened_at)
        .where(
            AccountInvitation.telegram_id == telegram_id,
            AccountInvitation.status == AccountInvitationStatus.OPENED,
            AccountInvitation.expires_at > now,
        )
        .order_by(AccountInvitation.opened_at.desc())
        .limit(1)
    ).first()
    if waiting is None:
        if not _last_opened_has_ended(db, telegram_id, now):
            return False, None
        # The person opened the link, and it was replaced or expired before
        # they shared the number: they need a new link, not a sign-in.
        if telegram_sign_in._limited(telegram_id):
            return True, None
        logger.info("invitation link refused", extra={"outcome": "ended"})
        return True, _reply(telegram_id, "invalid", telegram_sign_in._REMOVE_KEYBOARD)
    # The number answers whatever this Telegram account opened last: a
    # website sign-in opened after the invitation takes it first.
    later_sign_in = db.scalar(
        select(TelegramSignIn.id)
        .where(
            TelegramSignIn.telegram_id == telegram_id,
            TelegramSignIn.status == TelegramSignInStatus.OPENED,
            TelegramSignIn.expires_at > now,
            TelegramSignIn.opened_at > waiting.opened_at,
        )
        .limit(1)
    )
    if later_sign_in is not None:
        return False, None
    if telegram_sign_in._limited(telegram_id):
        return True, None
    contact = message.get("contact")
    forwarded = any(key in message for key in ("forward_origin", "forward_from", "forward_date"))
    owner = contact.get("user_id") if isinstance(contact, dict) else None
    raw_phone = contact.get("phone_number") if isinstance(contact, dict) else None
    # As for signing in (D-101): only the sender's own number, shared and
    # not forwarded, proves anything.
    if (
        forwarded
        or owner != telegram_id
        or isinstance(owner, bool)
        or not isinstance(raw_phone, str)
    ):
        return True, telegram_sign_in._reply(
            telegram_id, "own_number_only", telegram_sign_in._ASK_FOR_PHONE
        )
    # Locks in the order used everywhere for Telegram (D-093): the user's
    # row, then their link, then the Telegram account's lock (`_attach`).
    user = telegram_link._lock_user(db, waiting.user_id)
    row = db.scalar(
        select(AccountInvitation)
        .where(AccountInvitation.id == waiting.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if (
        row is None
        or row.status != AccountInvitationStatus.OPENED
        or row.telegram_id != telegram_id
        or row.expires_at <= now
    ):
        return True, _reply(telegram_id, "invalid", telegram_sign_in._REMOVE_KEYBOARD)
    failure: AccountInvitationFailure | None
    try:
        phone = normalize_phone(raw_phone if raw_phone.startswith("+") else f"+{raw_phone}")
    except InvalidPhoneNumber:
        failure = AccountInvitationFailure.PHONE_NOT_ETHIOPIAN
    else:
        failure = _accept(db, row, user, telegram_id, phone, now)
    telegram_ref = telegram_link._telegram_ref(telegram_id)
    # Used once, whatever the outcome.
    row.finished_at = now
    if failure is not None:
        row.status = AccountInvitationStatus.REFUSED
        row.failure_reason = failure.value
        db.flush()
        audit.record_by(
            db, Actor.system(), "account.invitation_refused", "user", user.id,
            after={
                "invitation_id": str(row.id),
                "reason": failure.value,
                "telegram_ref": telegram_ref,
            },
        )  # fmt: skip
        logger.info("invitation refused", extra={"outcome": failure.value})
        return True, _reply(telegram_id, "refused", telegram_sign_in._REMOVE_KEYBOARD)
    row.status = AccountInvitationStatus.USED
    db.flush()
    # The account has its person now: no other link for it works any more.
    _revoke_open(db, user.id, now)
    _switch_off_other_seats(db, row)
    audit.record_by(
        db, Actor(type="user", user_id=user.id), "account.invitation_used", "user", user.id,
        after={
            "invitation_id": str(row.id),
            "kind": row.kind,
            "telegram_ref": telegram_ref,
        },
    )  # fmt: skip
    logger.info("invitation accepted", extra={"outcome": "used"})
    return True, _reply(telegram_id, "accepted", telegram_sign_in._REMOVE_KEYBOARD)


def _last_opened_has_ended(db: DbSession, telegram_id: int, now: datetime) -> bool:
    """Whether the last thing this Telegram account opened is an invitation
    that ended before its number came: replaced by a newer link, or past its
    time. One it accepted, or was refused, is finished business."""
    last = db.execute(
        select(AccountInvitation.status, AccountInvitation.expires_at, AccountInvitation.opened_at)
        .where(
            AccountInvitation.telegram_id == telegram_id,
            AccountInvitation.opened_at.is_not(None),
        )
        .order_by(AccountInvitation.opened_at.desc())
        .limit(1)
    ).first()
    if last is None or not (
        last.status == AccountInvitationStatus.REVOKED
        or (last.status == AccountInvitationStatus.OPENED and last.expires_at <= now)
    ):
        return False
    later_sign_in = db.scalar(
        select(TelegramSignIn.id)
        .where(
            TelegramSignIn.telegram_id == telegram_id,
            TelegramSignIn.opened_at > last.opened_at,
        )
        .limit(1)
    )
    return later_sign_in is None


def _switch_off_other_seats(db: DbSession, row: AccountInvitation) -> None:
    """A link conveys only what its maker gave: every team seat another shop
    gave to the same number is switched off (never deleted) when the link is
    accepted, and that shop can add the person again. For a staff link, every
    shop's seat. A seat being given or removed at this very moment is as if it
    came just after or just before."""
    others = [SellerMember.user_id == row.user_id, SellerMember.is_active]
    if row.seller_id is not None:
        others.append(SellerMember.seller_id != row.seller_id)
    switched_off = db.execute(
        update(SellerMember)
        .where(*others)
        .values(is_active=False)
        .returning(SellerMember.id, SellerMember.seller_id, SellerMember.role)
        .execution_options(synchronize_session=False)
    ).all()
    for seat in switched_off:
        audit.record_by(
            db, Actor.system(), "seller_member.remove", "seller_member", seat.id,
            before={
                "seller_id": str(seat.seller_id),
                "user_id": str(row.user_id),
                "role": seat.role,
            },
            after={"reason": "another_invitation_accepted", "invitation_id": str(row.id)},
        )  # fmt: skip


def _accept(
    db: DbSession,
    row: AccountInvitation,
    user: User,
    telegram_id: int,
    phone: str,
    now: datetime,
) -> AccountInvitationFailure | None:
    """Connect the Telegram account to the locked account, or say why not.
    Every rule is checked again now: whatever changed since the link was
    made is respected."""
    problem = _problem(db, user, AccountInvitationKind(row.kind), row.seller_id)
    if problem is not None:
        return problem
    if user.phone != phone:
        return AccountInvitationFailure.PHONE_MISMATCH
    refused = telegram_link._attach(
        db, user, telegram_id, now, Actor(type="user", user_id=user.id), "invitation"
    )
    if refused is None:
        return None
    if refused == TelegramLinkFailure.TELEGRAM_IN_USE:
        return AccountInvitationFailure.TELEGRAM_IN_USE
    if refused == TelegramLinkFailure.ACCOUNT_INACTIVE:
        return AccountInvitationFailure.ACCOUNT_INACTIVE
    return AccountInvitationFailure.ACCOUNT_IN_USE
