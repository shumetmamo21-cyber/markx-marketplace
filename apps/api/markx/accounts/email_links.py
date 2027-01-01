"""One-time links by email (D-122): confirming an email address, and "Forgot
password?".

Only while this server sends email (`Config.email_on`): with it off nothing
here is offered, nothing is asked for and nothing is sent, and everything
works as it did before D-122.

**Two halves.** A request (`ask_reset`, `ask_confirmation`) only checks, counts
and leaves one message for the worker in the outbox; the worker (`handle`)
decides whether there is anything to send, makes the link and hands the
email to the mail server. So a request does the same work, takes the same
time and gets the same answer whether or not an account has the address
(the founder's rule), and no answer ever says what the worker decided. What
someone who watches their own emails or the next answers may still work out
is written down in D-122 ("What remains"). The address someone typed is not
kept: the message names the account, or nobody.

**The link** is `/{language}/{page}#{token}`: 256 random bits after the `#`,
which a browser never sends to a server, so no log on the way holds it.
MarkX stores a keyed hash (`EmailLink`). A link works once, until it
expires, for its own purpose, and only while the account still has the
address it went to. Opening the page uses nothing up (mail programs open
links on their own to check them): only pressing the button there does.

**Confirming an address** needs both the link and a session of the account
that has the address (PROVISIONAL P-122-7). Otherwise someone could make an
account with another person's address and wait for that person to confirm it
for them.

**Correcting an address** that is not confirmed yet (F-38, option b, D-128;
`ask_correction`). The new address waits beside the old one
(`users.new_email`) until its link is opened, signed in to the account; only
then is it the account's address, confirmed at once. Until then the person
signs in with the old one, so a second mistake locks nobody out, and the
answer is the same whether or not another account has the new address: only
the worker looks, sends nothing then, and says so to nobody. It needs the
password. Asking ends every open link of the old address, and a request for
one that still waits in the outbox sends none.

**"Forgot password?" by email** follows the rules of recovery through
Telegram (D-119):

* the link is proof for `auth.email_reset_minutes` (30, as Telegram's proof)
  and works once;
* it goes to an address its owner has confirmed (P-122-6), or to one nobody
  ever confirmed while the account holds nothing yet (`_holds_nothing`, the
  founder's rule, D-131): so the owner of a mailbox gets their address back
  from whoever typed it, and using the link confirms it. Never for a staff
  account (P-119-10) or a blocked one. Nobody is told so;
* the new password's rules are checked first, so a weak one never uses up the
  link; every session of the account ends, every other open link and staff
  code too; it is in the audit log and the person is told;
* a valid link always works, whatever the limits; only wrong ones count,
  against the place they come from, and always get the same answer: no wait
  makes an old link work. Nothing ever locks the account;
* the page says which account the link is for (`check_reset`), so nobody
  chooses a password for someone else's account by mistake;
* for `auth.email_reset_telegram_block_days` the account then connects no
  Telegram account (as after a staff code, P-119-20), so whoever got into the
  mailbox cannot bind their own Telegram to the account for good.

**Limits** (PROVISIONAL P-122-3 to P-122-5), counted alike whether or not an
account has the address:

* per network address and per network (`_count_request`). People signed in,
  and browsers that have signed in to the account before, have a daily count
  of their own per network (`_count_ours`), which strangers never touch (D-119,
  the lesson of D1). It comes after the person's own share. Someone with many
  accounts can still use it up, so then these people count as everyone else
  there does and are not refused: they are never worse off than a stranger.
  New accounts have a count of their own there (D-208), and each purpose its part of the
  total, so one network's new accounts never take the links of whoever forgot a password;
* per email address: one network can only use up a part of the address's
  share, so a stranger cannot by themselves stop the owner. For
  confirmations this counts per inbox (`_inbox`): `name+1@`, `name+2@` and,
  at Gmail, `n.ame@` all reach the same person. One account of each inbox
  (`_holds_the_inbox`) keeps its own share when others used up the inbox's:
  strangers who make accounts with a person's inbox do not stop that person;
* per account, in the worker (`notifications.email.reserve`), with a part kept
  for browsers that have signed in to it before;
* the total for any 24 hours, always under 400 (P-122-1).
"""

from __future__ import annotations

import contextlib
import logging
import secrets
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from markx.accounts import browsers, passwords, recovery_codes, service
from markx.accounts.models import (
    AccountInvitation,
    AccountInvitationStatus,
    Address,
    DataRequest,
    EmailLink,
    EmailLinkPurpose,
    Session,
    SessionKind,
    SignInMethod,
    StaffMember,
    TeamInvitation,
    TeamInvitationStatus,
    User,
    UserStatus,
)
from markx.accounts.signed_in import after_sign_in
from markx.audit import service as audit
from markx.audit.service import Actor
from markx.core import ratelimit
from markx.core import settings_store as settings
from markx.core.botcheck import FORGOT_PASSWORD_ACTION, get_bot_check
from markx.core.brand import BRAND
from markx.core.config import get_config
from markx.core.db import session_scope
from markx.core.errors import AppError, Conflict, PermissionDenied, RateLimited
from markx.core.ids import uuid7
from markx.core.security import hash_password, keyed_hash
from markx.notifications import email, email_texts, security
from markx.notifications import service as notifications
from markx.notifications.models import EmailPurpose, EmailStatus, Outbox
from markx.orders.models import Order
from markx.sellers.models import SellerMember

logger = logging.getLogger("markx.accounts.email_links")

TOPIC_LINK = "email.link"
_PAGES = {EmailLinkPurpose.CONFIRM: "confirm-email", EmailLinkPurpose.RESET: "reset-password"}
_HOUR = timedelta(hours=1)
_DAY = timedelta(days=1)

# PROVISIONAL (P-122-4): how many links one network may ask for with one
# email address: less than the address's own share, so that one stranger
# never uses all of it. The same numbers hold for a browser that has signed
# in to the account before, on its own count, and for the confirmations of
# one account.
ASKED_PER_HOUR = 3
ASKED_PER_DAY = 5
# PROVISIONAL (P-122-3): so many requests a day are kept on each network for
# people who are signed in and browsers that have signed in to the account they
# ask for, all of them together; after that they count among everyone else
# there. What one network may ask for is less than the total of 24 hours; that new accounts never take
# the emails of whoever forgot the password is held by the parts of that total (P-122-2, D-166).
OURS_PER_NETWORK_PER_DAY = 50
# PROVISIONAL (P-208-7): what new accounts and the orders of guests of one network may ask for in any 24
# hours, both together, beside what `auth.email_requests_per_network_per_day` leaves to whoever forgot
# the password. All that one network can get is less than four fifths of the emails of a day, which
# are few (`test_one_network_never_takes_everyones_emails`).
NEWS_PER_NETWORK_PER_DAY = 150

# How long the worker keeps trying while the mail server takes nothing. Someone
# who forgot their password is waiting now; a confirmation can come later.
GIVE_UP = {
    EmailLinkPurpose.RESET: timedelta(minutes=15),
    EmailLinkPurpose.CONFIRM: timedelta(hours=6),
}
DEFERRED_WAITS = email.DEFERRED_WAITS
# When the total for 24 hours was used up between the request and the worker.
_NO_ROOM_WAIT = {
    EmailLinkPurpose.RESET: timedelta(minutes=5),
    EmailLinkPurpose.CONFIRM: timedelta(hours=1),
}
# PROVISIONAL (P-122-11): a wait after trouble with the mail server that is
# longer than this is said to everyone, for as long as it lasts; in a shorter
# one the link is promised, because the worker soon tries again.
WAIT_TOLD = timedelta(minutes=5)


def _now() -> datetime:
    return datetime.now(UTC)


# -- what this server offers ----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Offered:
    on: bool
    reset_minutes: int
    confirm_hours: int


def offered(db: DbSession) -> Offered:
    """For the website: whether to offer links by email, and how long they
    live. A total of 0 a day stops all email, so nothing is offered then."""
    return Offered(
        on=get_config().email_on and settings.get_int(db, "email.daily_total") > 0,
        reset_minutes=settings.get_int(db, "auth.email_reset_minutes"),
        confirm_hours=settings.get_int(db, "auth.email_confirm_hours"),
    )


def _resettable(db: DbSession, user: User) -> bool:
    """Links that choose a new password go only to an address its owner has
    confirmed (P-122-6), or to one of an account that holds nothing yet
    (D-131); and never for staff: they keep their own ways back in (P-119-10)."""
    if user.email_confirmed_at is not None:
        return service.active_staff_for(db, user.id) is None
    return _holds_nothing(db, user)


def _holds_nothing(db: DbSession, user: User) -> bool:
    """Whether there is nothing in this account that its reader should not see
    or could lose (the founder's list, D-131): no order, no shop or
    application, no place in a team, no open invitation, no saved address, no
    Telegram, no staff role. Nor a phone number: somebody proved that one."""
    if user.phone is not None or user.bound_telegram_id is not None:
        return False
    if user.telegram_id is not None:
        return False
    return not db.scalar(
        select(
            or_(
                exists().where(Order.buyer_user_id == user.id),
                # Its own shop, an application and a place in somebody's team,
                # now or before.
                exists().where(SellerMember.user_id == user.id),
                exists().where(StaffMember.user_id == user.id),
                exists().where(
                    AccountInvitation.user_id == user.id,
                    AccountInvitation.status.in_(
                        (AccountInvitationStatus.PENDING, AccountInvitationStatus.OPENED)
                    ),
                ),
                exists().where(
                    TeamInvitation.accepted_by_user_id == user.id,
                    TeamInvitation.status == TeamInvitationStatus.ACCEPTED,
                ),
                exists().where(Address.user_id == user.id),
                # What they asked MarkX to do with their data, and wrote to it:
                # nobody else's to read or to carry out (PROVISIONAL P-131-5).
                exists().where(DataRequest.user_id == user.id),
            )
        )
    )


def recovers(db: DbSession, user: User) -> bool:
    """For the signed-in person's own pages: whether "Forgot password?" by
    email would work for this account, so no page promises a link that never
    comes. Nobody else is ever told."""
    return passwords.email_can_reset(db, user)


# -- asking for a link ------------------------------------------------------------------------


def _refuse_while_off() -> None:
    """Checked first, so nothing is counted or kept while email is off."""
    if not get_config().email_on:
        raise AppError(
            "email_sending_off",
            f"{BRAND} does not send email yet. Use another way.",
            status_code=403,
        )


# A count: its name, its limit and how long it runs; None: in any 24 hours (D-208).
_Bucket = tuple[str, int, timedelta]
_AnyBucket = tuple[str, int, timedelta | None]


def _requests_paused(details: dict[str, Any] | None = None) -> RateLimited:
    return RateLimited(
        "email_requests_paused",
        "Too many emails were asked for from here. Please wait and try again.",
        details=details,
    )


def _everyones(db: DbSession, ip: str | None, whose: str = "email") -> list[_AnyBucket]:
    """The counts of one network address and of its network (P-122-3), of `whose` requests. That of
    the network is of any 24 hours: many buyers share it, so it stands high, and around midnight
    it must not let twice as many through (D-208)."""
    news = whose != "email"
    return [
        (
            f"{whose}:ip:{ip or 'unknown'}",
            settings.get_int(db, "auth.email_requests_per_ip_per_hour"),
            _HOUR,
        ),
        (
            f"{'email:news' if news else whose}:net:{service._network_of(ip)}",
            NEWS_PER_NETWORK_PER_DAY
            if news
            else settings.get_int(db, "auth.email_requests_per_network_per_day"),
            None,
        ),
    ]


def _ours(ip: str | None) -> _Bucket:
    return f"email:ours:net:{service._network_of(ip)}", OURS_PER_NETWORK_PER_DAY, _DAY


def _count_request(db: DbSession, ip: str | None, whose: str = "email") -> None:
    """A request that may send an email, from someone MarkX does not know."""
    for bucket, limit, window in _everyones(db, ip, whose):
        try:
            if window is None:
                ratelimit.hit_in_any_day(bucket, limit)
            else:
                ratelimit.hit(bucket, limit, window)
        except RateLimited as exc:
            raise _requests_paused(exc.details) from exc


def _count_ours(db: DbSession, ip: str | None) -> None:
    """The same for someone signed in, and for a browser that has signed in to
    the account it asks for: a count that strangers on the same network never
    touch (D-119). Someone with many accounts can use it up (found in the
    second review), so after that the request counts as everyone else's
    there. Always last, after the person's own share (P-122-4): what is
    refused before takes nothing from the others."""
    bucket, limit, window = _ours(ip)
    try:
        ratelimit.hit(bucket, limit, window)
    except RateLimited:
        _count_request(db, ip)


def _refuse_from_a_full_network(db: DbSession, ip: str | None) -> None:
    """For the same people, before their own share is counted: where the
    network has no room in either count, the refusal takes nothing of what
    they may still ask for somewhere else. It only looks."""

    def full(bucket: _AnyBucket) -> int | None:
        name, limit, window = bucket
        if window is None:
            return ratelimit.full_in_any_day(name, limit)
        return ratelimit.seconds_left(window) if ratelimit.current(name, window) >= limit else None

    if full(_ours(ip)) is not None:
        for bucket in _everyones(db, ip):
            if (seconds := full(bucket)) is not None:
                raise _requests_paused({"retry_after_seconds": seconds})


def _address_paused(details: dict[str, Any] | None = None) -> RateLimited:
    return RateLimited(
        "email_address_paused",
        "Several links were already asked for with this email address. Look in its "
        "inbox and in the spam folder, or wait and try again.",
        details=details,
    )


def _hit_for_address(buckets: list[_Bucket]) -> None:
    for bucket, limit, window in buckets:
        try:
            ratelimit.hit(bucket, limit, window)
        except RateLimited as exc:
            raise _address_paused(exc.details) from exc


def count_for_a_guest(db: DbSession, what: str, address: str | None, ip: str | None) -> None:
    """The limits of "Forgot password?" for an email that a buyer without an account asks for
    (D-167): one network's, and one inbox's for `what`, both counted apart from those of an
    account, so that nobody waits for a new password because of an order."""
    _count_request(db, ip, "email:guest")
    if address is not None:
        place = f"email:guest:{what}:{passwords._email_ref(inbox_of(address))}"
        _hit_for_address(_share(db, place, ip))


def _part(place: str) -> list[_Bucket]:
    """The part of a share that one network, browser or account may use."""
    return [(place, ASKED_PER_HOUR, _HOUR), (f"{place}:day", ASKED_PER_DAY, _DAY)]


def _share(db: DbSession, place: str, ip: str | None) -> list[_Bucket]:
    """One address's or inbox's share (P-122-4). The part one network may use
    is counted first: once it is gone, that network's further requests no
    longer reach the whole count, so they take nothing from anyone else."""
    return [
        *_part(f"{place}:net:{service._network_of(ip)}"),
        (place, settings.get_int(db, "auth.email_per_address_per_hour"), _HOUR),
        (f"{place}:day", settings.get_int(db, "auth.email_per_address_per_day"), _DAY),
    ]


def _count_for_address(db: DbSession, address: str, ip: str | None, known: str | None) -> None:
    """By inbox, as confirmations are, whoever has an account and whoever has
    none: since a link may go to an address nobody confirmed (D-131), many
    accounts could otherwise fill one person's inbox."""
    place = f"email:ask:{passwords._email_ref(inbox_of(address))}"
    if known is not None:
        _hit_for_address(_part(f"{place}:browser:{known}"))
        return
    _hit_for_address(_share(db, place, ip))


# Mail that ignores dots in the part before the "@" (Google's own help says so).
_DOTS_MEAN_NOTHING = frozenset({"gmail.com", "googlemail.com"})


def inbox_of(address: str) -> str:
    """Whose inbox an address reaches, for counting only: many mail services
    deliver `name+anything@` to `name@`, and Gmail also ignores dots. Without
    this someone could make a new address, and a new account, for every
    email they want to send to one person."""
    local, _, domain = address.partition("@")
    name = local.split("+", 1)[0]
    if domain in _DOTS_MEAN_NOTHING:
        name, domain = name.replace(".", ""), "gmail.com"
    return f"{name or local}@{domain}"


def _holds_the_inbox(db: DbSession, user: User) -> bool:
    """Whether this is the one account of its inbox that keeps its own share of
    confirmations when the inbox's is used up: the account whose address has
    no `+something`, or else the oldest one. MarkX cannot know whose inbox it
    is; this is the best guess, and never more than one account, so one
    person's inbox still gets only so many emails (P-122-4)."""
    assert user.email is not None
    name, _, domain = inbox_of(user.email).partition("@")
    local, domains = func.split_part(User.email, "@", 1), {domain}
    if domain in _DOTS_MEAN_NOTHING:
        local, domains = func.replace(local, ".", ""), set(_DOTS_MEAN_NOTHING)
    first = db.scalar(
        select(User.id)
        .where(
            func.split_part(User.email, "@", 2).in_(domains),
            (local == name) | local.startswith(f"{name}+", autoescape=True),
            User.status == UserStatus.ACTIVE,
        )
        .order_by(local != name, User.created_at, User.id)
        .limit(1)
    )
    return first == user.id


def refuse_while_none_goes_out(db: DbSession, purpose: EmailPurpose, now: datetime) -> None:
    """The total for 24 hours is used up, or the mail server takes nothing
    from MarkX: said to everyone alike, whatever address they typed, instead
    of a promise nobody keeps."""
    wait = email.pause(db, now)
    waits = wait is not None and wait.length > WAIT_TOLD
    if waits or not email.has_room(db, purpose, now):
        raise AppError(
            "email_unavailable_now",
            f"{BRAND} cannot send email right now. Please try again later.",
            status_code=503,
        )


@dataclass(frozen=True, slots=True)
class _Ask:
    """One request for a link, as it waits in the outbox for the worker."""

    purpose: EmailLinkPurpose
    user_id: uuid.UUID | None  # None: no account has the address
    language: str
    asked_at: datetime
    # Asked for in a browser that has signed in to the account before.
    known_browser: bool = False
    # How often the mail server did not take this email for its own reasons.
    deferred: int = 0

    @classmethod
    def read(cls, payload: dict[str, Any]) -> _Ask:
        return cls(
            purpose=EmailLinkPurpose(payload["purpose"]),
            user_id=uuid.UUID(payload["user_id"]) if payload["user_id"] is not None else None,
            language=str(payload["language"]),
            asked_at=datetime.fromisoformat(payload["asked_at"]),
            known_browser=bool(payload.get("known_browser", False)),
            deferred=int(payload.get("deferred", 0)),
        )

    def written(self) -> dict[str, Any]:
        return {
            "purpose": self.purpose.value,
            "user_id": str(self.user_id) if self.user_id is not None else None,
            "language": self.language,
            "asked_at": self.asked_at.isoformat(),
            "known_browser": self.known_browser,
            "deferred": self.deferred,
        }


def _leave_for_the_worker(db: DbSession, ask: _Ask, run_after: datetime | None = None) -> None:
    notifications.enqueue(db, TOPIC_LINK, ask.written(), run_after=run_after)


def ask_reset(
    db: DbSession,
    *,
    raw_email: str,
    language: str,
    ip: str | None,
    bot_token: str | None,
    browser_token: str | None,
) -> None:
    """ "Forgot password?" by email. Returns the same nothing, after the same
    work, whether or not an account has the address."""
    _refuse_while_off()
    # A robot that fails the check counts against nobody's limits.
    if not get_bot_check(FORGOT_PASSWORD_ACTION).verify(bot_token, ip):
        raise PermissionDenied("bot_check_failed", "We could not confirm you are a person.")
    try:
        address = passwords.parse_email(raw_email)
    except AppError:
        _count_request(db, ip)
        raise
    now = _now()
    user = db.scalar(select(User).where(User.email == address))
    known = passwords._known(db, user, browser_token, now)
    if user is not None and user.email_confirmed_at is None:
        # A browser that made an account with somebody's address says nothing
        # about whose address it is: it gets no share of its own (D-131).
        known = None
    if known is None:
        _count_request(db, ip)
    refuse_while_none_goes_out(db, EmailPurpose.RESET, now)
    if known is not None:
        _refuse_from_a_full_network(db, ip)
    _count_for_address(db, address, ip, known)
    if user is not None and known is not None:
        if not email.account_has_room(db, user.id, now, known_browser=True):
            # Said only to a browser that has signed in to the account: it is
            # not told that a link is on its way when none will come.
            raise _address_paused()
        _count_ours(db, ip)
    _leave_for_the_worker(
        db,
        _Ask(
            purpose=EmailLinkPurpose.RESET,
            user_id=user.id if user is not None else None,
            language=language,
            asked_at=now,
            known_browser=known is not None,
        ),
    )


def _to_confirm(user: User) -> str:
    """The address a link that confirms goes to: the corrected one while it
    waits (D-128), else the account's own."""
    address = user.new_email or user.email
    assert address is not None
    return address


def _count_confirmation(db: DbSession, user: User, ip: str | None) -> None:
    """Per account, and per inbox however its address is written. Strangers can
    use up the inbox's share with accounts of their own, day after day: the
    account that holds the inbox then still has its own (found in the second
    review). An address that only waits (D-128) holds no inbox: whether
    another account has it must not show here."""
    try:
        _hit_for_address(_part(f"email:confirm:user:{user.id}"))
    except RateLimited as exc:
        if user.new_email is None:
            raise
        # Asked for with this account, most of them for the old address.
        raise _requests_paused(exc.details) from exc
    inbox = f"email:confirm:inbox:{passwords._email_ref(inbox_of(_to_confirm(user)))}"
    try:
        _hit_for_address(_share(db, inbox, ip))
    except RateLimited:
        if user.new_email is not None or not _holds_the_inbox(db, user):
            raise


def ask_confirmation(
    db: DbSession, user: User, session: Session, *, language: str, ip: str | None
) -> None:
    """The signed-in person asks for a link that confirms their address."""
    _refuse_while_off()
    passwords._require_customer_session(session)
    if user.email is None:
        raise Conflict("no_password_yet", "Add an email address and a password first.")
    if user.email_confirmed_at is not None:
        raise Conflict("email_already_confirmed", "Your email address is already confirmed.")
    now = _now()
    refuse_while_none_goes_out(db, EmailPurpose.CONFIRM, now)
    _refuse_from_a_full_network(db, ip)
    _count_confirmation(db, user, ip)
    _count_ours(db, ip)
    _leave_for_the_worker(db, _confirmation_of(user, language, now))


def ask_correction(
    db: DbSession,
    user: User,
    session: Session,
    *,
    raw_email: str,
    password: str,
    language: str,
    ip: str | None,
    actor: Actor,
) -> None:
    """The signed-in person corrects an address that is not confirmed yet
    (F-38, option b, D-128), with the password. The new address waits, a link
    goes to it, and the old links end. Returns the same nothing, after the
    same work, whether or not another account has the new address. The
    account's own address, typed again, takes a correction back."""
    _refuse_while_off()
    passwords._require_customer_session(session)
    if user.email is None:
        raise Conflict("no_password_yet", "Add an email address and a password first.")
    # Counted before the password is looked at, and together with the tries to
    # change it: looking keeps a processor busy for a moment, and whoever has
    # somebody's session gets no more guesses for coming here too (found in
    # the review of D-128).
    ratelimit.hit(f"password:change:user:{user.id}", passwords.CHANGES_PER_ACCOUNT_PER_HOUR, _HOUR)
    user = passwords._lock_user(db, user.id)
    assert user.email is not None
    if user.email_confirmed_at is not None:
        raise Conflict("email_already_confirmed", "Your email address is already confirmed.")
    now = _now()
    # Before anything about the address: whoever does not know the password
    # learns nothing and counts against nobody's emails.
    passwords.prove_current_password(db, user, session, password, now=now)
    address = passwords._parse_new_email(raw_email)
    before = _to_confirm(user)
    refuse_while_none_goes_out(db, EmailPurpose.CONFIRM, now)
    _refuse_from_a_full_network(db, ip)
    user.new_email, user.new_email_asked_at = (
        (None, None) if address == user.email else (address, now)
    )
    _count_confirmation(db, user, ip)
    _count_ours(db, ip)
    db.flush()
    _end_confirmations(db, user, now)
    audit.record_by(
        db, actor, "account.email_correction_asked", "user", user.id,
        before={"email": passwords.mask_email(before)},
        after={"email": passwords.mask_email(address)},
    )  # fmt: skip
    _leave_for_the_worker(db, _confirmation_of(user, language, now))


def _end_confirmations(db: DbSession, user: User, now: datetime) -> None:
    """Every open link that confirms an address of this account."""
    db.execute(
        update(EmailLink)
        .where(
            EmailLink.user_id == user.id,
            EmailLink.purpose == EmailLinkPurpose.CONFIRM.value,
            EmailLink.used_at.is_(None),
            EmailLink.revoked_at.is_(None),
        )
        .values(revoked_at=now)
        .execution_options(synchronize_session=False)
    )


def _confirmation_of(user: User, language: str, now: datetime) -> _Ask:
    return _Ask(purpose=EmailLinkPurpose.CONFIRM, user_id=user.id, language=language, asked_at=now)


def send_first_confirmation(
    db: DbSession, user: User, *, language: str, ip: str | None, signed_in: bool = False
) -> bool:
    """The confirmation MarkX sends by itself when someone makes an account
    with an email address, or adds one (`signed_in`). It never stands in the
    way of either: past a limit nothing is sent, and the account page offers
    the link again, as the page that promised it says. Returns whether an
    email was asked for."""
    if not offered(db).on:
        return False
    try:
        if signed_in:
            _refuse_from_a_full_network(db, ip)
        else:  # new accounts are free to make: they count as strangers, but never take a link to a
            # new password from somebody behind the same address (D-208)
            _count_request(db, ip, "email:new")
        _count_confirmation(db, user, ip)
        if signed_in:
            _count_ours(db, ip)
    except AppError as exc:
        logger.info("no first confirmation", extra={"user_id": str(user.id), "why": exc.code})
        return False
    _leave_for_the_worker(db, _confirmation_of(user, language, _now()))
    return True


# -- the worker's half -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Ready:
    """A link and its delivery record, both committed; not sent yet."""

    record_id: uuid.UUID
    link_id: uuid.UUID
    message: email.OutgoingEmail


def _token_hash(purpose: EmailLinkPurpose, token: str) -> bytes:
    return keyed_hash("email-link", purpose.value, token)


def _new_token() -> str:
    """256 random bits in letters a to f and digits: nothing at the end that a
    mail program could take for the end of a sentence and leave off."""
    return secrets.token_hex(32)


def _may_have(db: DbSession, user: User, ask: _Ask) -> bool:
    """Whether this account gets this link at all. Never said to anyone."""
    if user.email is None or user.status != UserStatus.ACTIVE:
        return False
    if ask.purpose is EmailLinkPurpose.CONFIRM:
        if user.new_email is None or user.new_email_asked_at is None:
            return user.email_confirmed_at is None
        # Asked for before the address was corrected: the correction asked for
        # its own. And none goes to an address that another account has (D-128).
        return ask.asked_at >= user.new_email_asked_at and not _taken(db, user, user.new_email)
    changed = user.password_changed_at
    # After a new password was chosen nobody is waiting for a link any more.
    return _resettable(db, user) and (changed is None or changed <= ask.asked_at)


def _taken(db: DbSession, user: User, address: str) -> bool:
    """Whether another account has this address. Never said to anyone who has
    not opened a link that went to it."""
    return db.scalar(select(User.id).where(User.email == address, User.id != user.id)) is not None


def _prepare(ask: _Ask, now: datetime) -> _Ready | email.NoRoom | None:
    """The link and its place in the total, in a transaction of their own,
    committed before the mail server is called. None: nothing to send."""
    assert ask.user_id is not None
    origin = get_config().public_origin
    with session_scope() as db:
        user = db.scalar(select(User).where(User.id == ask.user_id).with_for_update(key_share=True))
        if user is None or not _may_have(db, user, ask):
            return None
        assert user.email is not None
        reset = ask.purpose is EmailLinkPurpose.RESET
        address = user.email if reset else _to_confirm(user)
        record = email.reserve(
            db,
            purpose=EmailPurpose(ask.purpose.value),
            address=address,
            user_id=user.id,
            now=now,
            known_browser=ask.known_browser,
        )
        if isinstance(record, email.NoRoom):
            return record
        token = _new_token()
        minutes = settings.get_int(db, "auth.email_reset_minutes")
        hours = settings.get_int(db, "auth.email_confirm_hours")
        link = EmailLink(
            id=uuid7(),
            user_id=user.id,
            purpose=ask.purpose.value,
            email_ref=email.address_reference(address),
            token_hash=_token_hash(ask.purpose, token),
            created_at=now,
            expires_at=now + (timedelta(minutes=minutes) if reset else timedelta(hours=hours)),
        )
        db.add(link)
        links = {
            language: f"{origin}/{language}/{_PAGES[ask.purpose]}#{token}"
            for language in email_texts.LANGUAGES
        }
        contact = settings.get_text(db, "support.contact")
        message = (
            email_texts.reset_email(
                to=address, language=ask.language, links=links, minutes=minutes,
                contact=contact, origin=origin, confirmed=user.email_confirmed_at is not None,
            )
            if reset
            else email_texts.confirm_email(
                to=address, language=ask.language, links=links, hours=hours,
                contact=contact, origin=origin,
                recovers=service.active_staff_for(db, user.id) is None,
                corrected=user.new_email is not None,
            )
        )  # fmt: skip
        return _Ready(record_id=record.id, link_id=link.id, message=message)


def _end_link(link_id: uuid.UUID) -> None:
    """The email certainly did not go out: nobody has the link."""
    with session_scope() as db:
        db.execute(
            update(EmailLink)
            .where(EmailLink.id == link_id, EmailLink.used_at.is_(None))
            .values(revoked_at=_now())
        )


def _again_later(db: DbSession, ask: _Ask, when: datetime, why: str) -> None:
    """Leave the same request for later, or give it up once it is too old.
    A new message rather than an error: the outbox gives up after eight
    errors whatever they are, and calls for help each time."""
    if when - ask.asked_at > GIVE_UP[ask.purpose]:
        _given_up(ask, why)
        return
    _leave_for_the_worker(db, ask, run_after=when)


def _given_up(ask: _Ask, why: str) -> None:
    logger.warning("email link given up", extra={"email_purpose": ask.purpose.value, "why": why})


def handle(db: DbSession, row: Outbox) -> None:
    """The worker's handler for `email.link`: one request, at most one email."""
    ask = _Ask.read(row.payload)
    if ask.user_id is None or not get_config().email_on:
        return  # no account has the address, or email was switched off since
    now = _now()
    if now - ask.asked_at > GIVE_UP[ask.purpose]:
        _given_up(ask, "too_old")
        return
    wait = email.pause(db, now)
    if wait is not None:
        # The mail server took nothing a moment ago: it is not called again
        # for this one, so other messages the worker has are not held up.
        _again_later(db, ask, wait.until, "paused")
        return
    ready = _prepare(ask, now)
    if ready is None:
        return
    if isinstance(ready, email.NoRoom):
        if ready is email.NoRoom.TOTAL:
            _again_later(db, ask, now + _NO_ROOM_WAIT[ask.purpose], "total_reached")
        else:
            logger.info("email link not sent", extra={"why": "account_share_used"})
        return
    try:
        email.send_reserved(ready.record_id, email.get_email_sender(), ready.message)
    except email.EmailSendError as exc:
        if exc.status is not EmailStatus.FAILED:
            return  # it may have gone out: never a second one
        _end_link(ready.link_id)
        again = email.when_again(db, exc.code, ask.deferred)
        if again is not None:
            _again_later(db, replace(ask, deferred=again.deferred), again.when, exc.code.value)
        elif exc.code is email.EmailErrorCode.EMAIL_DEFERRED:
            _given_up(ask, exc.code.value)
        return
    audit.record_by(
        db, Actor.system(), "account.email_link_sent", "user", ask.user_id,
        after={"purpose": ask.purpose.value, "link_id": str(ready.link_id)},
    )  # fmt: skip


# -- using a link --------------------------------------------------------------------------------


def _not_valid() -> AppError:
    # One answer for every reason: not a link, used, replaced, expired, or
    # another account's.
    return AppError(
        "email_link_invalid",
        "This link does not work: it was used already, it has expired, or it is for another "
        "account. Ask for a new one.",
        status_code=400,
    )


def _find(db: DbSession, purpose: EmailLinkPurpose, token: str) -> EmailLink | None:
    return db.scalar(select(EmailLink).where(EmailLink.token_hash == _token_hash(purpose, token)))


def _locked(db: DbSession, link: EmailLink) -> EmailLink:
    """The link as it is now, held until this request ends. Always after the
    account's row, so two links of one account never wait for each other. A
    second safety: that row alone already keeps every other request away
    from a link that can still be used."""
    row = db.scalar(
        select(EmailLink)
        .where(EmailLink.id == link.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    assert row is not None
    return row


def _went_to(link: EmailLink, address: str | None) -> bool:
    return address is not None and bytes(link.email_ref) == email.address_reference(address)


def _open(link: EmailLink, address: str | None, now: datetime) -> bool:
    return (
        link.used_at is None
        and link.revoked_at is None
        and link.expires_at > now
        and _went_to(link, address)
    )


def confirm(db: DbSession, user: User, session: Session, *, token: str, actor: Actor) -> User:
    """The signed-in person confirms their account's address with the link
    MarkX emailed to it. Opened again once it is confirmed, the link says so
    again instead of looking broken. No limit here: 256 random bits are not
    guessed, and a limit would only ever stop the right link after old ones.
    A link that went to a corrected address makes it the account's (D-128)."""
    passwords._require_customer_session(session)
    found = _find(db, EmailLinkPurpose.CONFIRM, token)
    if found is not None and found.user_id == user.id and _went_to(found, user.new_email):
        return _confirm_corrected(db, user, found, actor)
    user = passwords._lock_user(db, user.id)
    if found is None or found.user_id != user.id:
        raise _not_valid()
    link = _locked(db, found)
    now = _now()
    if user.email is None or not _went_to(link, user.email):
        raise _not_valid()
    if user.email_confirmed_at is not None:
        return user
    if not _open(link, user.email, now):
        raise _not_valid()
    link.used_at = now
    user.email_confirmed_at = now
    db.flush()
    _end_confirmations(db, user, now)
    audit.record_by(
        db, actor, "account.email_confirmed", "user", user.id,
        after={"email": passwords.mask_email(user.email), "link_id": str(link.id)},
    )  # fmt: skip
    return user


def _confirm_corrected(db: DbSession, user: User, found: EmailLink, actor: Actor) -> User:
    """The corrected address becomes the account's, confirmed (D-128). Whoever
    opened this link has the inbox, so they are told when another account got
    the address first. The address is locked before the account, as when one
    is added (D-119): of two who want it at once, one waits and is told."""
    address = user.new_email
    assert address is not None
    passwords._lock_email(db, address)
    user = passwords._lock_user(db, user.id, new_address=True)
    if user.email == address and user.email_confirmed_at is not None:
        # Pressed twice at once: the other press has done it, and this one
        # says so again (as in `confirm`).
        return user
    link = _locked(db, found)
    now = _now()
    if user.new_email != address or not _open(link, address, now):
        raise _not_valid()
    taken = Conflict(
        "email_in_use",
        f"This email address belongs to another {BRAND} account. Use another address, or "
        "sign in to that account with it.",
    )
    if _taken(db, user, address):
        raise taken
    before = user.email
    assert before is not None
    link.used_at = now
    try:
        with db.begin_nested():
            user.email, user.email_confirmed_at = address, now
            user.new_email = user.new_email_asked_at = None
            db.flush()
    except IntegrityError:
        raise taken from None
    _end_confirmations(db, user, now)
    audit.record_by(
        db, actor, "account.email_corrected", "user", user.id,
        before={"email": passwords.mask_email(before)},
        after={"email": passwords.mask_email(address), "link_id": str(link.id)},
    )  # fmt: skip
    security.tell(db, user, security.EMAIL_CORRECTED)
    return user


def _resets(db: DbSession, link: EmailLink, user: User, now: datetime) -> bool:
    """Whether a link can choose a new password for the account now. Asked
    again when it is used: the account may have become a staff account since it
    was sent (P-119-10), or, with an address nobody confirmed, may hold
    something by now (D-131)."""
    return _open(link, user.email, now) and _resettable(db, user)


def _wrong_link(db: DbSession, ip: str | None) -> AppError:
    """A wrong or old link counts like a wrong password from this place
    (D-119), but it is always told so: "wait and try again" would be no help
    with a link that no wait brings back, and 256 random bits are not
    guessed."""
    with contextlib.suppress(RateLimited):
        passwords._count_attempt(db, ip)
    return _not_valid()


def _refuse_blocked(user: User) -> None:
    """Said to whoever has a link that works, as to whoever knows the
    account's password: they are the account's owner."""
    if user.status != UserStatus.ACTIVE:
        raise PermissionDenied("account_blocked", "This account cannot sign in.")


def check_reset(db: DbSession, *, token: str, ip: str | None) -> str:
    """Which account a link chooses a password for, as `a…@example.com`: shown
    before the person types one, so that a link someone else sent them is
    not taken for their own. Uses nothing up. Any link that would be refused
    is refused here, in the same words."""
    link = _find(db, EmailLinkPurpose.RESET, token)
    user = db.get(User, link.user_id) if link is not None else None
    if link is None or user is None or not _resets(db, link, user, _now()):
        raise _wrong_link(db, ip)
    _refuse_blocked(user)
    assert user.email is not None
    return passwords.mask_email(user.email)


def reset(
    db: DbSession,
    *,
    token: str,
    new_password: str,
    ip: str | None,
    user_agent: str | None,
    previous_session_token: str | None,
    browser_token: str | None = None,
) -> tuple[User, str]:
    """The link from the email and a new password: the password is replaced,
    every session of the account ends, and this browser is signed in. A valid
    link always works, whatever the limits."""
    # The rules that need no account, before anything else.
    passwords._check_new_password(db, new_password, "")
    found = _find(db, EmailLinkPurpose.RESET, token)
    user = passwords._lock_user(db, found.user_id) if found is not None else None
    link = _locked(db, found) if found is not None else None
    now = _now()
    if user is None or link is None or not _resets(db, link, user, now):
        raise _wrong_link(db, ip)
    _refuse_blocked(user)
    assert user.email is not None
    minimum = passwords._check_new_password(db, new_password, user.email)
    link.used_at = now
    user.password_hash = hash_password(new_password, min_length=minimum)
    user.password_changed_at = now
    actor = Actor(type="user", user_id=user.id, ip=ip)
    if user.email_confirmed_at is None:
        # Whoever opened this link has the mailbox: the address is theirs, and
        # so is the account, which holds nothing yet (D-131). What somebody
        # else asked for with it ends: a corrected address that still waited
        # (D-128), its links, and what their browser was trusted with.
        user.email_confirmed_at = now
        user.new_email = user.new_email_asked_at = None
        _end_confirmations(db, user, now)
        browsers.forget_all(db, user.id)
        service.google_ends(db, user)
        audit.record_by(
            db, actor, "account.email_confirmed", "user", user.id,
            after={"email": passwords.mask_email(user.email), "link_id": str(link.id)},
        )  # fmt: skip
    elif user.google_email != user.email:
        # Connected by whoever knew the old password, perhaps: this link proves the mailbox, and says
        # nothing about another address at Google. The owner hears it, and can connect it again when the
        # days after a recovery are over (P-205-5).
        if user.google_sub is not None:
            security.tell(db, user, security.GOOGLE_TAKEN_OFF)
        service.google_ends(db, user)
    db.flush()
    recovery_codes.revoke_reset_links(db, user.id, now)
    recovery_codes.end_removal_for_staff(db, user.id, now, actor, "new_password")
    # Whoever knew the old password is signed out everywhere.
    passwords._end_other_sessions(db, user.id, None, now)
    if previous_session_token:
        service.end_session_by_token(db, previous_session_token)
    db.flush()
    session_token = service.start_session(
        db, user, kind=SessionKind.CUSTOMER, transport="cookie", ip=ip, user_agent=user_agent,
        method=SignInMethod.EMAIL_LINK,
    )  # fmt: skip
    audit.record_by(
        db, actor, "account.password_recovered", "user", user.id,
        after={"method": "email_link", "link_id": str(link.id)},
    )  # fmt: skip
    security.tell(db, user, security.PASSWORD_CHANGED)
    # The browser is known from now on; a staff code still waiting is ended.
    after_sign_in(db, user, browser_token=browser_token, now=now, actor=actor, tell_owner=False)
    return user, session_token
