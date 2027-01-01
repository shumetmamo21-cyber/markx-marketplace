"""Signing in on a page that is open inside Telegram (D-202).

Telegram opens MarkX with signed start-up data, which says whose Telegram it is. The page gives it to
`open_app` once, and then:

* **Somebody connected this Telegram account to an account of MarkX:** they are in at once.
* **They disconnected it:** they are asked first. Nobody else can have it (D-101, rule 2a).
* **Nobody has it:** nothing is made. They look around, and where an account is needed the page asks
  the one question of F-35: go on with this Telegram account as a new account (`create`), or sign in
  with the email address (`sign_in_with_email`). A phone number never decides (F-36).

**The start-up data says whose Telegram signed it, not whose phone shows the page:** somebody can put
their own behind the address of a link and pass that on. So the page uses it only inside Telegram's
app and only when Telegram opened the page itself (`apps/web/src/lib/foreign.ts`), and an account that
is there already is never connected by it: whoever signs in with an email address connects Telegram as
on the website, with a code that the bot shows in the Telegram which is really on that phone (D-130).

**The start-up data is good once and for minutes** (D-101, audit M4). Whoever looks around first and
orders later has to be known for longer, so its first use leaves a *visit*: whose Telegram the page
is open in, for `VISIT_HOURS` at the most. The page keeps its token in a cookie that no script reads.
A visit holds no account. An account that is there already is entered with it only while it is as
fresh as a "recent" sign-in has to be (D-130); later Telegram has to open MarkX anew.

**The session is a cookie, as in every browser** (this changes D-012 and blueprint F.4, which wanted
a header). MarkX's pages are made on the server, and a page that is opened by a link carries cookies
and nothing else. Telegram's apps show a page by itself, not inside another one, so its cookies are
those of the site. Where Telegram runs in a browser the page would stand inside another site's, and
there it only offers to open MarkX beside it (`/tg`).

**One phone, two Telegram accounts:** both share the cookies. So whatever was signed in ends when
another Telegram account opens MarkX (`Session.telegram_ref`).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any
from urllib.parse import parse_qsl

from sqlalchemy import exists, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from markx.accounts import passwords, recovery_codes, service, telegram_link, telegram_sign_in
from markx.accounts.models import (
    Session,
    SessionKind,
    SignInMethod,
    TelegramAppVisit,
    User,
    UserStatus,
)
from markx.accounts.signed_in import after_sign_in
from markx.audit import service as audit
from markx.audit.service import Actor
from markx.core.errors import AppError, Conflict, PermissionDenied
from markx.core.ids import uuid7
from markx.core.phone import InvalidPhoneNumber, mask_phone, normalize_phone
from markx.core.security import hash_token, keyed_hash, new_token
from markx.orders.models import Order
from markx.rules import service as rules

logger = logging.getLogger("markx.inside")

# PROVISIONAL (P-202-1): so long a page may stay open inside Telegram and still be known. Whoever
# comes back later opens MarkX from Telegram again, which takes one press.
VISIT_HOURS = 12
# How long the number is waited for that Telegram sends to the bot.
PHONE_WAITS = timedelta(minutes=3)
NAME_LIMIT = 80


class Standing(StrEnum):
    """What MarkX knows of the Telegram account in which the page is open."""

    NONE = "none"  # the page is not open inside Telegram, or for too long
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"  # its owner took it off; it comes back with their yes
    NEW = "new"  # no account has it
    BEING_REMOVED = "being_removed"  # taken off for good, and that can still be called back
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class Opened:
    standing: Standing
    visit_token: str | None  # None: the page has it already
    # Signed in by this opening.
    user: User | None = None
    session_token: str | None = None
    # Whoever was signed in before is so no more.
    ended: bool = False
    # Another Telegram account opened MarkX here before: its cart is not this one's.
    other_person: bool = False


def _now() -> datetime:
    return datetime.now(UTC)


def ref(telegram_id: int) -> bytes:
    return keyed_hash("telegram-app", str(telegram_id))


def visit_of(db: DbSession, token: str | None, *, lock: bool = False) -> TelegramAppVisit | None:
    """The visit of this page, while it lasts."""
    if not token:
        return None
    query = select(TelegramAppVisit).where(
        TelegramAppVisit.token_hash == hash_token(token),
        TelegramAppVisit.ended_at.is_(None),
        TelegramAppVisit.expires_at > _now(),
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return db.scalar(query)


def _needed(db: DbSession, token: str | None) -> TelegramAppVisit:
    visit = visit_of(db, token, lock=True)
    if visit is None:
        raise _open_again()
    return visit


def _open_again() -> AppError:
    return AppError(
        "telegram_app_open_again",
        "This page has been open for a long time. Open it again from Telegram.",
        status_code=409,
    )


def _owner_id(db: DbSession, telegram_id: int) -> uuid.UUID | None:
    return db.scalar(
        select(User.id).where(
            or_(User.telegram_id == telegram_id, User.bound_telegram_id == telegram_id)
        )
    )


def standing_of(db: DbSession, telegram_id: int) -> Standing:
    owner = _owner_id(db, telegram_id)
    if owner is None:
        return Standing.NEW
    user = db.get_one(User, owner)
    if user.status != UserStatus.ACTIVE:
        return Standing.BLOCKED
    if recovery_codes.telegram_removal_waits(db, user.id):
        return Standing.BEING_REMOVED
    return Standing.CONNECTED if user.telegram_id == telegram_id else Standing.DISCONNECTED


def _live(db: DbSession, token: str | None) -> tuple[Session, User] | None:
    found = service.resolve_session(db, token) if token else None
    return found if found is not None and found[0].transport == "cookie" else None


def _first_name(raw: str | None) -> str | None:
    cleaned = " ".join("".join(c for c in raw or "" if c.isprintable()).split())
    return cleaned[:NAME_LIMIT] or None


def _start_session(
    db: DbSession, user: User, telegram_id: int, now: datetime, *, ip: str | None,
    user_agent: str | None, browser_token: str | None, is_new_account: bool = False,
) -> str:  # fmt: skip
    """Signs in as any sign-in does: it ends the same way, and its owner is told of it the first time
    on this phone, not each time MarkX is opened inside their own Telegram (P-130-3)."""
    token = service.start_session(
        db, user, kind=SessionKind.CUSTOMER, transport="cookie", ip=ip, user_agent=user_agent,
        method=SignInMethod.MINI_APP,
    )  # fmt: skip
    _mark(db, token, telegram_id)
    after_sign_in(
        db, user, browser_token=browser_token, now=now,
        actor=Actor(type="user", user_id=user.id, ip=ip), is_new_account=is_new_account,
    )  # fmt: skip
    return token


def _mark(db: DbSession, session_token: str, telegram_id: int) -> None:
    db.execute(
        update(Session)
        .where(Session.token_hash == hash_token(session_token))
        .values(telegram_ref=ref(telegram_id))
    )


def open_app(
    db: DbSession, *, init_data: str, ip: str | None, user_agent: str | None,
    session_token: str | None, visit_token: str | None, browser_token: str | None,
) -> Opened:  # fmt: skip
    """The page was opened inside Telegram: its start-up data, used up by this."""
    telegram_link.require_linking_available()
    identity = service.verify_telegram_init_data(init_data, db=db)
    signature = dict(parse_qsl(init_data, keep_blank_values=True))["hash"]
    digest = service.init_data_digest(signature)
    now = _now()
    earlier = visit_of(db, visit_token, lock=True)
    before = _live(db, session_token)
    # The same page loaded once more has the same data, and its own visit already.
    again = earlier is not None and earlier.data_digest == digest
    if not again:
        service.use_init_data_once(db, signature, "sign_in")
    standing = standing_of(db, identity.id)
    if again:
        return Opened(standing=standing, visit_token=None)
    other_person = earlier is not None and earlier.telegram_id != identity.id
    if earlier is not None:
        earlier.ended_at = now
        earlier.phone = None
    token = new_token()
    language = "en" if (identity.language or "").startswith("en") else "am"
    db.add(
        TelegramAppVisit(
            token_hash=hash_token(token), data_digest=digest, telegram_id=identity.id,
            first_name=_first_name(identity.first_name), language=language, created_at=now,
            expires_at=now + timedelta(hours=VISIT_HOURS), may_write=identity.may_write,
        )
    )  # fmt: skip
    db.flush()
    if standing is Standing.CONNECTED:
        user = _lock_connected(db, identity.id)
        if user is not None:
            if session_token and before is not None:
                service.end_previous_session(db, user, session_token)
            made = _start_session(
                db, user, identity.id, now, ip=ip, user_agent=user_agent,
                browser_token=browser_token,
            )  # fmt: skip
            _hears(db, user, identity.may_write)
            return Opened(standing, token, user, made, other_person=other_person)
        standing = standing_of(db, identity.id)
    # Nobody comes in by it. Whoever is signed in here goes on only if that was in this very
    # Telegram: with an email address, where the two could not be connected.
    if before is not None and (
        before[0].kind != SessionKind.CUSTOMER or before[0].telegram_ref != ref(identity.id)
    ):
        service.end_session(db, before[0])
        db.flush()
        return Opened(standing, token, ended=True, other_person=other_person)
    return Opened(standing, token, other_person=other_person)


def _lock_connected(db: DbSession, telegram_id: int) -> User | None:
    """The account with this Telegram account, held: it may be taken off at this very moment."""
    found = db.scalar(select(User.id).where(User.telegram_id == telegram_id))
    if found is None:
        return None
    user = telegram_link._lock_user(db, found)
    if user.telegram_id != telegram_id or user.status != UserStatus.ACTIVE:
        return None
    return user


def _hears(db: DbSession, user: User, may_write: bool) -> None:
    if may_write and user.telegram_refused_at is not None:
        user.telegram_refused_at = None
        db.flush()


# -- what the page may ask -------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Known:
    standing: Standing
    first_name: str | None = None
    ask_to_write: bool = False
    ask_for_shop: bool = False
    # An account that is there is entered from this page without opening it anew.
    fresh: bool = False


def _fresh(visit: TelegramAppVisit, now: datetime) -> bool:
    return visit.created_at >= now - timedelta(minutes=passwords.RECENT_SIGN_IN_MINUTES)


def known(db: DbSession, visit_token: str | None, user: User | None) -> Known:
    visit = visit_of(db, visit_token)
    if visit is None:
        return Known(Standing.NONE)
    # Telegram's own question comes with somebody's first order. Whoever said no then is not asked
    # with every other one: the page of the order says how news can come there (D-166). Only news of
    # an account with this very Telegram come here: nobody else is promised any. A guest keeps the
    # order in their Telegram from the page after it (D-167).
    # Whoever sends a shop's application waits for MarkX's answer, ordered before or not (D-207).
    could = not visit.may_write and user is not None and user.telegram_id == visit.telegram_id
    ask = could and not db.scalar(
        select(exists().where(Order.buyer_user_id == (user.id if user else None)))
    )
    return Known(
        standing_of(db, visit.telegram_id), visit.first_name, ask, could, _fresh(visit, _now())
    )


def enter(
    db: DbSession, *, visit_token: str | None, ip: str | None, user_agent: str | None,
    session_token: str | None, browser_token: str | None,
) -> tuple[User, str]:  # fmt: skip
    """ "Sign in", pressed inside Telegram by whoever has an account with it: after signing out, or
    after "Disconnect Telegram", which connects it again as on the website (D-101)."""
    telegram_link.require_linking_available()
    visit, now = _needed(db, visit_token), _now()
    owner = _owner_id(db, visit.telegram_id)
    if owner is None:
        raise Conflict("telegram_not_linked", "No account uses this Telegram account.")
    if not _fresh(visit, now):
        raise _open_again()
    user = telegram_link._lock_user(db, owner)
    telegram_link._lock_telegram_account(db, visit.telegram_id)
    standing = standing_of(db, visit.telegram_id)
    if standing is Standing.BLOCKED:
        raise PermissionDenied("account_blocked", "This account cannot sign in.")
    if standing is Standing.BEING_REMOVED:
        raise Conflict(
            "telegram_app_being_removed", "This Telegram account is being taken off its account."
        )
    if standing is Standing.NEW or user.bound_telegram_id != visit.telegram_id:
        raise telegram_sign_in._busy()
    telegram_sign_in._reconnect(db, user, visit.telegram_id, now)
    _end_the_one_before(db, user, session_token)
    return user, _start_session(
        db, user, visit.telegram_id, now, ip=ip, user_agent=user_agent, browser_token=browser_token
    )


def _end_the_one_before(db: DbSession, user: User, session_token: str | None) -> None:
    if session_token:
        service.end_previous_session(db, user, session_token)


def create(
    db: DbSession, *, visit_token: str | None, language: str, rules_seen: dict[str, int] | None,
    ip: str | None, user_agent: str | None, session_token: str | None, browser_token: str | None,
) -> tuple[User, str]:  # fmt: skip
    """ "Go on with this Telegram account": a new account that has it and nothing else (F-35)."""
    telegram_link.require_linking_available()
    visit, now = _needed(db, visit_token), _now()
    telegram_link._lock_telegram_account(db, visit.telegram_id)
    if _owner_id(db, visit.telegram_id) is not None:
        # Made or connected meanwhile, perhaps by a second press.
        raise Conflict("telegram_app_has_account", "This Telegram account has an account already.")
    user = User(
        id=uuid7(), phone=None, name=visit.first_name, language=language,
        telegram_id=visit.telegram_id, bound_telegram_id=visit.telegram_id, telegram_linked_at=now,
        # Nobody who never let the bot write to them is promised its messages (D-207).
        telegram_refused_at=None if visit.may_write else now,
    )  # fmt: skip
    try:
        with db.begin_nested():
            db.add(user)
            db.flush()
    except IntegrityError:
        raise telegram_sign_in._busy() from None
    audit.record_by(
        db, Actor(type="user", user_id=user.id, ip=ip), "account.created", "user", user.id,
        after={"method": "mini_app"},
    )  # fmt: skip
    rules.registered(db, user, rules_seen)
    _end_the_one_before(db, user, session_token)
    return user, _start_session(
        db, user, visit.telegram_id, now, ip=ip, user_agent=user_agent,
        browser_token=browser_token, is_new_account=True,
    )  # fmt: skip


def sign_in_with_email(
    db: DbSession, *, visit_token: str | None, email: str, password: str, ip: str | None,
    user_agent: str | None, session_token: str | None, browser_token: str | None,
) -> tuple[User, str]:  # fmt: skip
    """ "I have an account with an email address": the usual sign-in with every limit of it (D-119),
    which ends when another Telegram account opens MarkX here. It connects nothing."""
    telegram_link.require_linking_available()
    visit = _needed(db, visit_token)
    user, token = passwords.sign_in(
        db, raw_email=email, password=password, ip=ip, user_agent=user_agent,
        previous_session_token=session_token, browser_token=browser_token,
        caller_holds_a_row=True,  # the visit
    )  # fmt: skip
    _mark(db, token, visit.telegram_id)
    return user, token


# -- the phone number ------------------------------------------------------------------------


def ask_for_phone(db: DbSession, visit_token: str | None) -> None:
    """The page is about to ask Telegram for the number. Telegram sends it to the bot, not to the
    page, so nobody can make one up (`phone_from_telegram`)."""
    visit = _needed(db, visit_token)
    visit.phone_asked_at = _now()
    visit.phone = None


def phone_from_telegram(db: DbSession, message: dict[str, Any], telegram_id: int) -> bool:
    """A number that somebody shared with the bot: whether a page inside their Telegram waits for it.
    A forwarded one, or somebody else's, is not theirs."""
    now = _now()
    visit = db.scalar(
        select(TelegramAppVisit)
        .where(
            TelegramAppVisit.telegram_id == telegram_id,
            TelegramAppVisit.ended_at.is_(None),
            TelegramAppVisit.expires_at > now,
            TelegramAppVisit.phone_asked_at > now - PHONE_WAITS,
        )
        .order_by(TelegramAppVisit.phone_asked_at.desc())
        .limit(1)
        .with_for_update()
    )
    if visit is None:
        return False
    contact = message.get("contact")
    owner = contact.get("user_id") if isinstance(contact, dict) else None
    raw = contact.get("phone_number") if isinstance(contact, dict) else None
    forwarded = any(key in message for key in ("forward_origin", "forward_from", "forward_date"))
    visit.phone = None
    if not forwarded and owner == telegram_id and isinstance(raw, str):
        try:
            visit.phone = normalize_phone(raw if raw.startswith("+") else f"+{raw}")
        except InvalidPhoneNumber:
            # From another country: the page says that one is to be typed.
            visit.phone_asked_at = None
    else:
        visit.phone_asked_at = None
    db.flush()
    return True


@dataclass(frozen=True, slots=True)
class Phone:
    state: str  # waiting, here, none
    phone: str | None = None
    # Another account has this number, so this one stays without it.
    of_another: bool = False


def take_phone(db: DbSession, visit_token: str | None, user: User | None) -> Phone:
    """The number, once it is there; then it is kept no longer. Telegram has confirmed it, so an
    account with this Telegram account and no number has it from now on, unless another account does
    (one number, one account; D-101)."""
    visit = _needed(db, visit_token)
    if visit.phone_asked_at is None or visit.phone_asked_at < _now() - PHONE_WAITS:
        return Phone("none")
    if visit.phone is None:
        return Phone("waiting")
    phone, visit.phone, visit.phone_asked_at = visit.phone, None, None
    db.flush()
    if user is not None and user.phone is None and user.bound_telegram_id == visit.telegram_id:
        return Phone("here", phone, of_another=not _add_phone(db, user, phone))
    return Phone("here", phone)


def forget_numbers(db: DbSession, now: datetime) -> int:
    """Numbers that Telegram sent and no page took in time: the page was closed."""
    late = db.scalars(
        update(TelegramAppVisit)
        .where(
            TelegramAppVisit.phone.is_not(None),
            TelegramAppVisit.phone_asked_at < now - PHONE_WAITS,
        )
        .values(phone=None, phone_asked_at=None)
        .returning(TelegramAppVisit.id)
        .execution_options(synchronize_session=False)
    ).all()
    return len(late)


def _add_phone(db: DbSession, user: User, phone: str) -> bool:
    """Whether the account has it now. False: another account does."""
    user = telegram_link._lock_user(db, user.id)
    telegram_sign_in._lock_phone(db, phone)
    if user.phone is not None:
        return True
    if db.scalar(select(exists().where(User.phone == phone))):
        return False
    try:
        with db.begin_nested():
            user.phone = phone
            db.flush()
    except IntegrityError:
        db.refresh(user)
        return False
    audit.record_by(
        db, Actor(type="user", user_id=user.id), "account.phone_added", "user", user.id,
        after={"phone": mask_phone(phone), "confirmed_by": "telegram"},
    )  # fmt: skip
    return True


# -- messages --------------------------------------------------------------------------------


def said_yes(db: DbSession, visit_token: str | None, user: User | None) -> None:
    """Telegram asked whether MarkX may write, and the person said yes. Telegram tells the bot as
    well; whichever comes first, the next message goes there."""
    visit = _needed(db, visit_token)
    visit.may_write = True
    if user is not None and user.telegram_id == visit.telegram_id:
        _hears(db, telegram_link._lock_user(db, user.id), True)


def end_visits(db: DbSession, telegram_id: int | None) -> None:
    """Signed out everywhere: no page that is still open inside Telegram brings anybody back."""
    if telegram_id is not None:
        db.execute(
            update(TelegramAppVisit)
            .where(TelegramAppVisit.telegram_id == telegram_id, TelegramAppVisit.ended_at.is_(None))
            .values(ended_at=_now(), phone=None)
        )
