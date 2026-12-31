"""Invitations to a team (F-37, option a, decided by the founder; D-127).

**Nobody joins a team by a typed phone number, and no account is ever made
from one.** Until D-127 a shop's owner or manager added a team member, and a
super administrator a member of staff, by typing a number; when nobody had
an account with it, MarkX made one. A number is not a person, and the
person might have had an account already, with an email address. Now:

1. **The inviter makes a link for one role** (`make`): a shop's owner or
   manager for that shop's team (`markx.sellers.service.invite_member`), a
   super administrator for MarkX's staff (`markx.admin.service.invite_staff`).
   MarkX makes a random 256-bit token, stores only a keyed hash of it, and
   answers `https://<markx>/<language>/invitation#<token>` once. What stands
   after the "#" is never sent to a server with the page.
2. **The person opens it, signed in to their own account** (`view`), sees
   who invites them and for which role, and **accepts or declines**
   (`accept`, `decline`). Nothing is added without their acceptance.
3. **The one who made the link sees who accepted, and confirms**
   (`markx.sellers.service.confirm_invitation`,
   `markx.admin.service.confirm_staff_invitation`). Only the confirmation
   makes the team seat or the staff account. Until then the person can see
   and do nothing: the link alone is not enough (PROVISIONAL P-127-1).

**The rules:**

* A link is for one person: once somebody has accepted or declined it,
  nobody else can use it. The person who accepted may take it back while it
  waits.
* Both sides have a name (PROVISIONAL P-127-8): whoever makes a link gives
  one when their account has none, so that the invited person sees who
  invites them, and so does the person who accepts. Only the maker sees who
  accepted; everyone else who manages the team sees that somebody did.
* It ends `auth.invitation_link_hours` after it was made (72, the same
  setting as the links of D-121), acceptance and confirmation included
  (PROVISIONAL P-127-2).
* Its maker can cancel it, and so can anyone else who may invite to that
  team (PROVISIONAL P-127-3). Only its maker can confirm it. The open links
  of whoever stops managing the team end with that (PROVISIONAL P-127-10):
  nobody could confirm them any more, and in a shop's team each would go on
  holding a place.
* Nobody accepts their own link (a database rule too).
* Every wrong, used, cancelled or old link gets one answer
  (`invitation_ended`), which says nothing about why.
* **Staff keep their own sign-in** (blueprint C.5): a password and an
  authenticator app. The invited person chooses both while accepting
  (`staff_setup`, then `accept` with the password and a code from the app),
  so the super administrator never knows them. They wait on the invitation,
  hashed and encrypted, and move to the staff account at the confirmation.
  Staff sign in with Telegram first (D-101), so a staff invitation is
  accepted only from a session that could take the staff step, and that was
  signed in a moment ago, as for a new password (PROVISIONAL P-127-9): a
  phone left signed in for weeks makes nobody a member of staff.

Making, accepting, declining, confirming and cancelling are each recorded in
the audit log, never with the token.
"""

from __future__ import annotations

import logging
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pyotp
from sqlalchemy import ColumnElement, func, or_, select, update
from sqlalchemy.orm import Session as DbSession
from sqlalchemy.orm import aliased

from markx.accounts import invitations, passwords, service
from markx.accounts.models import (
    AccountInvitationKind,
    Session,
    SessionKind,
    StaffMember,
    TeamInvitation,
    TeamInvitationStatus,
    User,
    UserStatus,
)
from markx.audit import service as audit
from markx.audit.service import Actor
from markx.core import ratelimit
from markx.core import settings_store as settings
from markx.core.brand import BRAND
from markx.core.config import get_config
from markx.core.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from markx.core.ids import uuid7
from markx.core.security import decrypt_text, encrypt_text, hash_password, keyed_hash
from markx.notifications import service as notifications
from markx.sellers.models import ReviewState, Seller, SellerKind, SellerMember, SellerStatus

logger = logging.getLogger("markx.teams")

LANGUAGES = ("am", "en")
# The page the link opens, after the language (`apps/web/src/lib/pages.ts`).
PAGE = "invitation"
OPEN = (TeamInvitationStatus.PENDING.value, TeamInvitationStatus.ACCEPTED.value)

# PROVISIONAL (P-127-4, D-127): how often one signed-in person may look at,
# accept or decline invitation links in an hour. A link cannot be guessed
# (256 random bits); the limit only keeps one account from trying by the
# thousand, and is far above what a person opening their link needs.
#   The engineer's guess; THE FOUNDER MUST CONFIRM OR CHANGE IT BEFORE MARKX
#   GOES LIVE.
LOOKS_PER_PERSON_PER_HOUR = 60

# PROVISIONAL (P-127-9, D-127): how long ago a future member of staff may have
# signed in when they set up their authenticator, as for a new password
# without the old one (P-119-11); and when they accept, so that whoever began
# in time can finish.
STAFF_SET_UP_WITHIN = timedelta(minutes=passwords.TELEGRAM_PROOF_MINUTES)
STAFF_ACCEPT_WITHIN = 2 * STAFF_SET_UP_WITHIN


@dataclass(frozen=True, slots=True)
class Made:
    """A new invitation. The link exists only in this answer."""

    invitation: TeamInvitation
    link: str


@dataclass(frozen=True, slots=True)
class View:
    """What the invited person sees of an invitation."""

    invitation: TeamInvitation
    # `open`: may be accepted or declined. `waiting`: accepted by this
    # person; its maker has not confirmed yet. `joined`: confirmed for this
    # person. `made_by_you`: the viewer made it.
    state: str
    shop_name: str | None
    invited_by: str | None
    # Why accepting would be refused, when the page should say so instead of
    # offering it.
    cannot_accept: str | None


def _now() -> datetime:
    return datetime.now(UTC)


def token_hash(token: str) -> bytes:
    """A keyed hash: a copy of the table alone cannot be turned into links."""
    return keyed_hash("team-invitation", token)


def link_for(token: str, language: str) -> str:
    language = language if language in LANGUAGES else "am"
    return f"{get_config().public_origin}/{language}/{PAGE}#{token}"


def is_open(row: TeamInvitation, now: datetime) -> bool:
    return row.status in OPEN and row.expires_at > now


def ended() -> NotFound:
    # One answer for a link that never was, was used by someone else, was
    # declined or cancelled, or is too old.
    return NotFound(
        "invitation_ended",
        "This invitation link does not work any more. Ask whoever invited you for a new one.",
    )


# -- the inviter ---------------------------------------------------------------------------------


def make(
    db: DbSession,
    actor: Actor,
    *,
    kind: AccountInvitationKind,
    seller_id: uuid.UUID | None,
    role: str,
    language: str,
    maker_name: str | None,
) -> Made:
    """A new link for one role. The caller has checked who may invite, which
    role, and that a place is free (`sellers.service.invite_member`,
    `admin.service.invite_staff`). `maker_name`: taken when the maker's
    account has no name yet, as an account made with Telegram; the invited
    person sees who invites them (P-127-8)."""
    assert actor.user_id is not None
    # One limit for every link a person makes, those of D-121 included.
    ratelimit.hit(
        f"invitation:by:{actor.user_id}",
        invitations.LINKS_PER_INVITER_PER_HOUR,
        timedelta(hours=1),
    )
    maker = db.get(User, actor.user_id)
    assert maker is not None
    _give_a_name(maker, maker_name)
    now = _now()
    token = secrets.token_hex(32)
    row = TeamInvitation(
        id=uuid7(),
        kind=kind.value,
        seller_id=seller_id,
        role=role,
        created_by_user_id=actor.user_id,
        token_hash=token_hash(token),
        created_at=now,
        expires_at=now + timedelta(hours=settings.get_int(db, "auth.invitation_link_hours")),
    )
    db.add(row)
    db.flush()
    audit.record_by(
        db, actor, "team_invitation.created", "team_invitation", row.id,
        after={
            "kind": row.kind,
            "seller_id": str(seller_id) if seller_id else None,
            "role": role,
            "expires_at": row.expires_at.isoformat(),
        },
    )  # fmt: skip
    logger.info("team invitation made", extra={"kind": row.kind})
    return Made(invitation=row, link=link_for(token, language))


def _give_a_name(user: User, name: str | None) -> None:
    """An account that has no name gets the one its owner gives now, in one
    line; one that has a name keeps it. Without either: `name_required`."""
    if not user.name:
        user.name = passwords._clean_name(name or "")


def of_someone_who_can_join() -> ColumnElement[bool]:
    """Nobody accepted yet, or an account that is in use. One that was blocked
    or deleted meanwhile joins no team (`accepted_person`), so its invitation
    is over: it holds no place and is not offered for confirmation."""
    return or_(
        TeamInvitation.accepted_by_user_id.is_(None),
        TeamInvitation.accepted_by_user_id.in_(
            select(User.id).where(User.status == UserStatus.ACTIVE.value)
        ),
    )


def open_count(db: DbSession, seller_id: uuid.UUID, now: datetime) -> int:
    """The invitations to this shop's team that still hold a place."""
    return int(
        db.scalar(
            select(func.count())
            .select_from(TeamInvitation)
            .where(
                TeamInvitation.seller_id == seller_id,
                TeamInvitation.status.in_(OPEN),
                TeamInvitation.expires_at > now,
                of_someone_who_can_join(),
            )
        )
        or 0
    )


def open_rows(
    db: DbSession, *, kind: AccountInvitationKind, seller_id: uuid.UUID | None, now: datetime
) -> list[tuple[TeamInvitation, User, User | None]]:
    """The open invitations of one team, oldest first: each with its maker
    and, once accepted, the person who accepted."""
    maker = aliased(User)
    person = aliased(User)
    where = [
        TeamInvitation.kind == kind.value,
        TeamInvitation.status.in_(OPEN),
        TeamInvitation.expires_at > now,
        of_someone_who_can_join(),
    ]
    where.append(
        TeamInvitation.seller_id == seller_id
        if seller_id is not None
        else TeamInvitation.seller_id.is_(None)
    )
    rows = db.execute(
        select(TeamInvitation, maker, person)
        .join(maker, maker.id == TeamInvitation.created_by_user_id)
        .outerjoin(person, person.id == TeamInvitation.accepted_by_user_id)
        .where(*where)
        .order_by(TeamInvitation.created_at, TeamInvitation.id)
    ).all()
    return [(row[0], row[1], row[2]) for row in rows]


def who_accepted(
    row: TeamInvitation, person: User | None, *, viewer_id: uuid.UUID, whole_number: bool
) -> dict[str, str | None] | None:
    """What the maker of a link sees of the person who accepted it, to know
    whom they are about to let in (PROVISIONAL P-127-8). The person was told
    so before accepting, so nobody else sees it: not the others who manage
    the team, who cannot confirm it either.

    A name is whatever its owner typed. The number is the one Telegram or an
    SMS code proved (a shop sees it whole, as in its team list; among staff
    the last four digits, as in the staff list). An email address is shown
    only once its owner has confirmed it (D-122): one that was only typed
    proves nothing about who this is.
    """
    if person is None or row.created_by_user_id != viewer_id:
        return None
    phone = person.phone
    return {
        "name": person.name,
        "phone": phone if whole_number else None,
        "phone_last4": phone[-4:] if phone else None,
        "email": person.email if person.email_confirmed_at is not None else None,
    }


def locked(
    db: DbSession,
    invitation_id: uuid.UUID,
    *,
    kind: AccountInvitationKind,
    seller_id: uuid.UUID | None,
) -> TeamInvitation:
    """One invitation of this team, locked. An invitation of another team is
    not found: its existence is nobody else's business."""
    where = [TeamInvitation.id == invitation_id, TeamInvitation.kind == kind.value]
    where.append(
        TeamInvitation.seller_id == seller_id
        if seller_id is not None
        else TeamInvitation.seller_id.is_(None)
    )
    row = db.scalar(
        select(TeamInvitation)
        .where(*where)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise NotFound("invitation_not_found", "That invitation was not found.")
    return row


def finish(
    db: DbSession,
    row: TeamInvitation,
    status: TeamInvitationStatus,
    by_user_id: uuid.UUID | None,
    now: datetime,
) -> None:
    """End an invitation. What a future member of staff chose never stays on
    a finished row (a database rule too)."""
    row.status = status.value
    row.finished_at = now
    row.finished_by_user_id = by_user_id
    row.staff_password_hash = None
    row.staff_totp_secret_encrypted = None
    row.staff_totp_step = None
    db.flush()


def to_confirm(row: TeamInvitation, actor: Actor, now: datetime) -> bool:
    """Whether this invitation is to be confirmed now by this person. False:
    it already was, by them (the answer to the first tap was lost). Anything
    else is refused."""
    if row.created_by_user_id != actor.user_id:
        raise PermissionDenied(
            "invitation_not_yours", "Only the person who made this invitation can confirm it."
        )
    if row.status == TeamInvitationStatus.CONFIRMED:
        return False
    if not is_open(row, now):
        raise Conflict(
            "invitation_over", "This invitation has ended. Make a new link for the person."
        )
    if row.status != TeamInvitationStatus.ACCEPTED:
        raise Conflict("invitation_not_accepted", "Nobody has accepted this invitation yet.")
    return True


def accepted_person(db: DbSession, row: TeamInvitation) -> User:
    """The account that accepted, locked. An account that was blocked or
    deleted meanwhile joins no team."""
    assert row.accepted_by_user_id is not None
    user = db.scalar(
        select(User).where(User.id == row.accepted_by_user_id).with_for_update(key_share=True)
    )
    if user is None or user.status != UserStatus.ACTIVE:
        raise Conflict(
            "invitation_over", "This invitation has ended. Make a new link for the person."
        )
    return user


def cancel(db: DbSession, actor: Actor, row: TeamInvitation) -> bool:
    """Cancel an open invitation (the row is locked). Cancelled twice is
    cancelled; one that was confirmed is not undone here. Returns whether it
    was open until now."""
    now = _now()
    if row.status == TeamInvitationStatus.CONFIRMED:
        raise Conflict(
            "invitation_already_confirmed",
            "This person is in the team already. Remove them from the list instead.",
        )
    if row.status not in OPEN:
        return False
    accepted_by = row.accepted_by_user_id if row.expires_at > now else None
    finish(db, row, TeamInvitationStatus.CANCELLED, actor.user_id, now)
    audit.record_by(
        db, actor, "team_invitation.cancelled", "team_invitation", row.id,
        before={"status": "accepted" if row.accepted_by_user_id else "pending"},
        after={"kind": row.kind, "seller_id": str(row.seller_id) if row.seller_id else None},
    )  # fmt: skip
    if accepted_by is not None:
        # They accepted and were waiting: nothing was added to their account.
        notifications.notify(db, accepted_by, "invitation.not_confirmed", {})
    return True


def end_open_links_of(
    db: DbSession,
    actor: Actor,
    maker_id: uuid.UUID,
    *,
    kind: AccountInvitationKind,
    seller_id: uuid.UUID | None,
) -> None:
    """Whoever made these links manages the team no longer (they left it, were
    taken off it, or their staff account was switched off or got another
    role): nobody could confirm them any more. The caller holds the team's
    own lock (the shop's row, or the staff table's)."""
    where = [
        TeamInvitation.created_by_user_id == maker_id,
        TeamInvitation.kind == kind.value,
        TeamInvitation.status.in_(OPEN),
    ]
    where.append(
        TeamInvitation.seller_id == seller_id
        if seller_id is not None
        else TeamInvitation.seller_id.is_(None)
    )
    rows = db.scalars(
        select(TeamInvitation)
        .where(*where)
        .order_by(TeamInvitation.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    for row in rows:
        cancel(db, actor, row)


def note_expired(db: DbSession, now: datetime) -> int:
    """The daily clean-up: an invitation whose time ran out is written down
    as expired, what a future member of staff chose is removed, and whoever
    had accepted and was waiting is told. The time itself decides everywhere
    else; this only tidies up."""
    waited = db.scalars(
        select(TeamInvitation.accepted_by_user_id)
        .where(
            TeamInvitation.status == TeamInvitationStatus.ACCEPTED.value,
            TeamInvitation.expires_at <= now,
        )
        .order_by(TeamInvitation.id)
    ).all()
    for user_id in waited:
        if user_id is not None:
            notifications.notify(db, user_id, "invitation.not_confirmed", {})
    result = db.execute(
        update(TeamInvitation)
        .where(TeamInvitation.status.in_(OPEN), TeamInvitation.expires_at <= now)
        .values(
            status=TeamInvitationStatus.EXPIRED.value,
            finished_at=now,
            staff_password_hash=None,
            staff_totp_secret_encrypted=None,
            staff_totp_step=None,
        )
        .execution_options(synchronize_session=False)
    )
    return int(getattr(result, "rowcount", 0) or 0)


# -- the invited person --------------------------------------------------------------------------


def _limit(user: User) -> None:
    ratelimit.hit(f"team-invitation:look:{user.id}", LOOKS_PER_PERSON_PER_HOUR, timedelta(hours=1))


def _customer_session(session: Session) -> None:
    # Staff powers and a person's own account never mix in one session
    # (blueprint C.1): an invitation is answered as oneself.
    if session.kind != SessionKind.CUSTOMER:
        raise PermissionDenied(
            "customer_session_required",
            "Sign out of the staff area and sign in to your own account to answer an invitation.",
        )


def _find(db: DbSession, token: str, *, lock: bool) -> TeamInvitation | None:
    query = select(TeamInvitation).where(TeamInvitation.token_hash == token_hash(token))
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return db.scalar(query)


def _shop(db: DbSession, row: TeamInvitation) -> Seller | None:
    """The shop of a shop's invitation, while it can still take people: not
    closed, approved (P-121-12) and not an individual seller."""
    if row.seller_id is None:
        return None
    seller = db.get(Seller, row.seller_id)
    if (
        seller is None
        or seller.status == SellerStatus.CLOSED
        or seller.kind == SellerKind.INDIVIDUAL
        or seller.review_state != ReviewState.APPROVED
    ):
        return None
    return seller


def _state(row: TeamInvitation, user: User, now: datetime) -> str | None:
    if row.status == TeamInvitationStatus.CONFIRMED:
        return "joined" if row.accepted_by_user_id == user.id else None
    if not is_open(row, now):
        return None
    if row.created_by_user_id == user.id:
        return "made_by_you"
    if row.status == TeamInvitationStatus.ACCEPTED:
        return "waiting" if row.accepted_by_user_id == user.id else None
    return "open"


def _cannot_accept(
    db: DbSession,
    row: TeamInvitation,
    user: User,
    session: Session,
    now: datetime,
    within: timedelta = STAFF_SET_UP_WITHIN,
) -> str | None:
    """Why this person cannot accept this open invitation, as a code the page
    has words for; None when they can. `within`: how long ago they may have
    signed in, for MarkX's staff."""
    if row.kind == AccountInvitationKind.STAFF:
        if db.scalar(select(StaffMember.id).where(StaffMember.user_id == user.id)) is not None:
            return "already_staff"
        if session.sign_in_method in service._NOT_FOR_STAFF:
            # Staff sign in with Telegram first, then add their password and
            # code (D-101, D-119): only such a session could ever use the
            # staff account this invitation leads to.
            return "staff_telegram_required"
        if session.created_at < now - within:
            # Sessions last for months. Whoever has the phone in their hand
            # now chooses a staff password: they sign in once more first.
            return "staff_sign_in_again"
        return None
    member = db.scalar(
        select(SellerMember.id).where(
            SellerMember.seller_id == row.seller_id,
            SellerMember.user_id == user.id,
            SellerMember.is_active,
        )
    )
    return "already_member" if member is not None else None


def _refusal(problem: str) -> Conflict | PermissionDenied:
    if problem == "already_staff":
        return Conflict("already_staff", "You already have a staff account.")
    if problem == "staff_telegram_required":
        return PermissionDenied(
            "staff_telegram_required",
            "Staff sign in with Telegram first, then with their password and code.",
        )
    if problem == "staff_sign_in_again":
        return PermissionDenied(
            "staff_sign_in_again",
            "You signed in a while ago. Sign out, continue with Telegram again, and open the "
            "link once more.",
        )
    return Conflict("already_member", "You are already in this team.")


def _still_in(db: DbSession, row: TeamInvitation, user: User) -> bool:
    """Whether the person this invitation let in is still there: a link that
    was confirmed says nothing more once they have left the team."""
    if row.seller_id is None:
        seat = select(StaffMember.id).where(StaffMember.user_id == user.id, StaffMember.is_active)
    else:
        seat = select(SellerMember.id).where(
            SellerMember.seller_id == row.seller_id,
            SellerMember.user_id == user.id,
            SellerMember.is_active,
        )
    return db.scalar(seat) is not None


def _view(db: DbSession, row: TeamInvitation, user: User, session: Session, now: datetime) -> View:
    state = _state(row, user, now)
    if state == "joined" and not _still_in(db, row, user):
        raise ended()
    seller = db.get(Seller, row.seller_id) if row.seller_id is not None else None
    if state is None or (state in ("open", "waiting") and row.seller_id and _shop(db, row) is None):
        raise ended()
    maker = db.get(User, row.created_by_user_id)
    return View(
        invitation=row,
        state=state,
        shop_name=seller.trade_name if seller is not None else None,
        invited_by=maker.name if maker is not None else None,
        cannot_accept=_cannot_accept(db, row, user, session, now) if state == "open" else None,
    )


def view(db: DbSession, user: User, session: Session, token: str) -> View:
    """Who invites this person, to which team and for which role."""
    _customer_session(session)
    _limit(user)
    row = _find(db, token, lock=False)
    if row is None:
        raise ended()
    return _view(db, row, user, session, _now())


def _open_for(
    db: DbSession, user: User, session: Session, token: str
) -> tuple[TeamInvitation, str, datetime]:
    _customer_session(session)
    _limit(user)
    now = _now()
    row = _find(db, token, lock=True)
    state = _state(row, user, now) if row is not None else None
    if row is None or state is None:
        raise ended()
    return row, state, now


def staff_setup(db: DbSession, user: User, session: Session, token: str) -> tuple[str, str]:
    """A new authenticator secret for the person about to accept a staff
    invitation: shown to them once, kept encrypted on the invitation. Asking
    again makes a new one and ends the one before."""
    row, state, now = _open_for(db, user, session, token)
    if row.kind != AccountInvitationKind.STAFF or state != "open":
        raise ended()
    problem = _cannot_accept(db, row, user, session, now)
    if problem is not None:
        raise _refusal(problem)
    secret = pyotp.random_base32()
    row.staff_totp_secret_encrypted = encrypt_text(secret)
    db.flush()
    label = user.phone or user.email or f"{BRAND}"
    uri = pyotp.TOTP(secret).provisioning_uri(name=label, issuer_name=get_config().totp_issuer)
    return secret, uri


def accept(
    db: DbSession,
    actor: Actor,
    user: User,
    session: Session,
    token: str,
    *,
    name: str | None = None,
    password: str | None = None,
    totp_code: str | None = None,
) -> View:
    """This person accepts, from their own signed-in account. It then waits
    for its maker's confirmation; nothing is added before that. Accepting a
    second time (the first answer was lost) changes nothing.

    `name` is needed when the account has none, and taken only then: whoever
    confirms has to recognise the person, and an account made with Telegram
    or a phone code knows only a number (P-127-8)."""
    row, state, now = _open_for(db, user, session, token)
    if state == "made_by_you":
        raise Conflict(
            "own_invitation", "You made this link yourself. Give it to the person you invite."
        )
    if state in ("waiting", "joined"):
        return _view(db, row, user, session, now)
    if row.seller_id is not None and _shop(db, row) is None:
        raise ended()
    problem = _cannot_accept(db, row, user, session, now, STAFF_ACCEPT_WITHIN)
    if problem is not None:
        raise _refusal(problem)
    _give_a_name(user, name)
    if row.kind == AccountInvitationKind.STAFF:
        if row.staff_totp_secret_encrypted is None:
            raise Conflict(
                "staff_setup_missing", "Set up your authenticator app first, then accept."
            )
        try:
            password_hash = hash_password(password or "")
        except ValueError as exc:
            raise ValidationFailed("password_too_short", str(exc)) from exc
        step = service._matching_totp_step(
            decrypt_text(row.staff_totp_secret_encrypted), (totp_code or "").strip(), now
        )
        if step is None:
            raise ValidationFailed(
                "staff_code_invalid",
                "That code is not right. Check the authenticator app, or set it up again.",
            )
        row.staff_password_hash = password_hash
        row.staff_totp_step = step
    row.status = TeamInvitationStatus.ACCEPTED.value
    row.accepted_by_user_id = user.id
    row.accepted_at = now
    db.flush()
    audit.record_by(
        db, actor, "team_invitation.accepted", "team_invitation", row.id,
        after={
            "kind": row.kind,
            "seller_id": str(row.seller_id) if row.seller_id else None,
            "role": row.role,
        },
    )  # fmt: skip
    # Its maker has something to confirm now.
    if row.seller_id is not None:
        notifications.notify(
            db, row.created_by_user_id, "seller.invitation_accepted",
            {"seller_id": str(row.seller_id)},
        )  # fmt: skip
    else:
        notifications.notify(db, row.created_by_user_id, "staff.invitation_accepted", {})
    logger.info("team invitation accepted", extra={"kind": row.kind})
    return _view(db, row, user, session, now)


def decline(db: DbSession, actor: Actor, user: User, session: Session, token: str) -> None:
    """This person declines, or takes their acceptance back while it waits.
    The link is used up either way. Declining twice changes nothing."""
    _customer_session(session)
    _limit(user)
    now = _now()
    row = _find(db, token, lock=True)
    if row is None:
        raise ended()
    if row.status == TeamInvitationStatus.DECLINED and row.finished_by_user_id == user.id:
        return
    state = _state(row, user, now)
    if state not in ("open", "waiting"):
        raise ended()
    withdrawn = state == "waiting"
    finish(db, row, TeamInvitationStatus.DECLINED, user.id, now)
    audit.record_by(
        db, actor, "team_invitation.declined", "team_invitation", row.id,
        after={
            "kind": row.kind,
            "seller_id": str(row.seller_id) if row.seller_id else None,
            "after_accepting": withdrawn,
        },
    )  # fmt: skip
    logger.info("team invitation declined", extra={"kind": row.kind})
