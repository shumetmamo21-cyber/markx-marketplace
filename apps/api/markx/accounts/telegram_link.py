"""Connecting a person's Telegram account to MarkX (D-093).

The person proves they control the Telegram account before it is linked;
nothing the browser says about Telegram (a username, a number, an id) is
believed. Two proofs are accepted:

* **The bot's one-time link** (`start_link`, `handle_update`). A signed-in
  person asks for a link; MarkX makes a random 256-bit token, stores only a
  keyed hash of it with the account, the sign-in session and an expiry, and
  answers `https://t.me/<bot>?start=<token>`. Opening it in Telegram sends
  the bot `/start <token>`; Telegram delivers that message to
  `POST /telegram/webhook` with the webhook secret in the
  `X-Telegram-Bot-Api-Secret-Token` header. The sender's id in that update
  comes from Telegram, not from the person. **Opening it connects nothing**
  (F-25, decided by the founder; D-130): the bot shows that Telegram account
  a code of six digits (`telegram_codes`), and it is connected once the code
  is typed on the account page, in the session that asked for the link
  (`enter_code`). So a link that somebody passes on ties nobody's Telegram to
  their account.
* **The Mini App's signed start-up data** (`link_with_init_data`), which
  Telegram signs with the bot token (`service.verify_telegram_init_data`).

Rules, each enforced here and backed by the database:

* A token is for one Telegram account: the first to open it. It is
  single-use (`status` leaves `pending` when the code is typed, when the link
  is refused, or after five wrong codes), expires, together with its code,
  after `telegram_link_ttl_minutes`, and is replaced by a newer one (one
  pending link per account: a partial unique index). It is never logged,
  audited or stored in plain text.
* Asking for one needs the account's password, or a sign-in of the last ten
  minutes (`passwords.prove_it_is_you`, D-130).
* Opening it and typing the code each check the account (still active) and
  the sign-in session that asked (not signed out, not expired).
* One Telegram account per MarkX account and one MarkX account per Telegram
  account (`users.telegram_id` is unique). The first Telegram account
  attached is remembered (`users.bound_telegram_id`, unique, never changed;
  cleared only when its owner takes it off for good, `telegram_removal`, D-135:
  D-101, P-101-6); disconnecting clears only
  `telegram_id`. An account can be connected again only to that Telegram
  account, and a remembered Telegram account only to its own account. Every link to one Telegram
  account takes the same advisory lock, so two at once cannot both pass.
* A refused link says the same thing whatever the reason, so nobody learns
  whether a Telegram account is linked elsewhere.
* The webhook handles one thing, `/start` in a private chat from a person,
  and remembers every update id it has handled, so a repeated delivery does
  nothing. It answers through the webhook reply itself; MarkX makes no call
  to Telegram here.
* Everything is OFF unless `MARKX_TELEGRAM_LINKING_ENABLED` is true and the
  bot's username and webhook secret are configured. Disconnecting always
  works.

Linking changes nothing about notifications already recorded: an earlier
`skipped` or `unavailable` delivery stays as it is and is never resent.
Future notifications reach Telegram only while a push provider is configured
(`MARKX_TELEGRAM_PUSH_PROVIDER`, D-092), and stop the moment the person
disconnects (the delivery reads `users.telegram_id` at each attempt).
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import Text, func, literal, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from markx.accounts import recovery_codes, telegram_codes
from markx.accounts.models import (
    Session,
    SessionKind,
    TelegramLinkFailure,
    TelegramLinkStatus,
    TelegramLinkToken,
    TelegramUpdate,
    User,
    UserStatus,
)
from markx.audit import service as audit
from markx.audit.service import Actor
from markx.core import ratelimit
from markx.core.brand import BRAND, named
from markx.core.config import get_config
from markx.core.db import session_scope
from markx.core.errors import (
    AppError,
    Conflict,
    NotAuthenticated,
    NotFound,
    PermissionDenied,
    RateLimited,
)
from markx.core.security import constant_time_equal, keyed_hash, new_token
from markx.notifications import push, security

logger = logging.getLogger("markx.accounts.telegram")

WEBHOOK_SECRET_HEADER = "x-telegram-bot-api-secret-token"  # noqa: S105 (a header name)
# Telegram's updates are a few kilobytes; anything larger is not one.
MAX_UPDATE_BYTES = 64 * 1024
# Links one account may ask for in an hour.
LINKS_PER_ACCOUNT_PER_HOUR = 10
# `/start <token>` attempts one Telegram account may make in an hour.
ATTEMPTS_PER_TELEGRAM_ACCOUNT_PER_HOUR = 20
# Webhook calls without the right secret one address may make in an hour.
REFUSED_WEBHOOK_CALLS_PER_HOUR = 30
# `secrets.token_urlsafe(32)`: 43 characters Telegram allows in a start parameter.
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
_START = re.compile(r"/start(?:@[A-Za-z0-9_]{5,32})?(?:[ \t]+(\S{1,64}))?[ \t]*")
_MAX_TELEGRAM_ID = 2**52  # Telegram promises ids fit in 52 bits
_MAX_UPDATE_ID = 2**63 - 1
# The first key of the advisory lock taken for one Telegram account. "MXTG".
_TELEGRAM_LOCK_SPACE = 0x4D585447


class ConnectionState(StrEnum):
    NOT_CONNECTED = "not_connected"
    PENDING = "pending"  # a link is waiting to be opened in Telegram
    # Opened: the bot shows a code, and this session may type it (D-130).
    WAITING_FOR_CODE = "waiting_for_code"
    CONNECTED = "connected"
    EXPIRED = "expired"  # the latest link was not used in time
    FAILED = "failed"  # the latest link was used but refused
    DISCONNECTED = "disconnected"  # the person disconnected Telegram


@dataclass(frozen=True, slots=True)
class Connection:
    available: bool
    state: ConnectionState
    # Whether a push provider carries notifications to Telegram at all
    # (D-092), so a "connected" page never implies messages that are not sent.
    messages_on: bool
    connected_at: datetime | None = None
    expires_at: datetime | None = None
    link: str | None = None
    # While a code is waited for: the wrong tries it still allows (D-130).
    tries_left: int | None = None
    # The latest link ended because of wrong codes. No other reason is said.
    wrong_codes: bool = False


class Outcome(StrEnum):
    """What a `/start <token>` came to. Logged and answered; never the token."""

    CODE_SHOWN = "code_shown"
    INVALID = "invalid"  # unknown, already used, replaced or cancelled
    EXPIRED = "expired"
    REFUSED = "refused"  # see TelegramLinkFailure


# The bot's answers, in both languages because the sender may not have a
# MarkX account at all. They name no account, phone number or reason.
REPLIES: dict[Outcome | str, str] = named(
    {
        # With the code on a line of its own above it (`telegram_codes.message`).
        Outcome.CODE_SHOWN: telegram_codes.both(
            am=f"ይህ ኮድ ይህን የቴሌግራም መለያ ከ[[brand:am]] መለያዎ ጋር ያገናኛል። {telegram_codes.NEVER_GIVE['am']} "
            "በ[[brand:am]] መለያዎ «ቴሌግራም አገናኝ»ን እርስዎ ራስዎ ካልጫኑ ምንም አያድርጉ፤ ኮዱ ሳይጻፍ ምንም አይገናኝም።",
            en="This code connects this Telegram account to your [[brand]] account. "
            f"{telegram_codes.NEVER_GIVE['en']} If you did not press “Connect Telegram” in your "
            "own [[brand]] account, do nothing: nothing is connected without the code.",
        ),
        Outcome.INVALID: telegram_codes.both(
            am="ይህ የማገናኛ ሊንክ አይሠራም ወይም ጊዜው አልፏል። በ[[brand:am]] መለያዎ ውስጥ አዲስ ሊንክ ይጠይቁ።",
            en="This connection link is not valid or has expired. Ask for a new one in your [[brand]] "
            "account.",
        ),
        Outcome.REFUSED: telegram_codes.both(
            am="ይህን የቴሌግራም መለያ ማገናኘት አልተቻለም። ወደ [[brand:am]] ይመለሱና እንደገና ይሞክሩ።",
            en="This Telegram account could not be connected. Return to [[brand]] and try again.",
        ),
        "help": telegram_codes.both(
            am="የ[[brand:am]] ማሳወቂያዎችን እዚህ ለመቀበል፣ በ[[brand:am]] መለያዎ ውስጥ «ቴሌግራም አገናኝ»ን ይጫኑ።",
            en="To get [[brand]] notifications here, open your [[brand]] account and choose “Connect "
            "Telegram”.",
        ),
    }
)
REPLIES[Outcome.EXPIRED] = REPLIES[Outcome.INVALID]


def _now() -> datetime:
    return datetime.now(UTC)


def linking_available() -> bool:
    return get_config().telegram_linking_ready


def bot_username() -> str | None:
    """The bot's public username, for t.me links (D-093, D-101)."""
    return get_config().telegram_bot_username


def _messages_on() -> bool:
    return push.get_push_sender() is not None


def require_linking_available() -> None:
    if not linking_available():
        raise AppError(
            "telegram_linking_unavailable",
            "Connecting Telegram is not available yet.",
            status_code=503,
        )


def token_hash(token: str) -> bytes:
    """A keyed hash: a copy of the table alone cannot be turned into links."""
    return keyed_hash("telegram-link", token)


def _telegram_ref(telegram_id: int) -> str:
    """A rate-limit key that does not reveal the Telegram id."""
    return keyed_hash("telegram-ref", str(telegram_id)).hex()[:32]


def _lock_user(db: DbSession, user_id: uuid.UUID) -> User:
    # FOR NO KEY UPDATE: rows that only reference the user can still be
    # written meanwhile (D-027).
    user = db.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    if user is None:
        raise NotFound("not_found", "Not found.")
    return user


def _lock_telegram_account(db: DbSession, telegram_id: int) -> None:
    db.execute(
        select(
            func.pg_advisory_xact_lock(
                _TELEGRAM_LOCK_SPACE, func.hashtext(literal(str(telegram_id), type_=Text))
            )
        )
    )


def _revoke_pending(db: DbSession, user_id: uuid.UUID, now: datetime) -> None:
    db.execute(
        update(TelegramLinkToken)
        .where(
            TelegramLinkToken.user_id == user_id,
            TelegramLinkToken.status == TelegramLinkStatus.PENDING,
        )
        .values(status=TelegramLinkStatus.REVOKED, finished_at=now, telegram_id=None)
        .execution_options(synchronize_session=False)
    )


# -- the person's own view -----------------------------------------------------------------


def connection_status(
    db: DbSession, user: User, session: Session | None = None, *, now: datetime | None = None
) -> Connection:
    """Where the person's own Telegram connection stands. Never the Telegram
    id. `session`: who asks; the code is waited for only where the link was
    asked for (D-130)."""
    now = now or _now()
    available = linking_available()
    on = _messages_on()
    if user.telegram_id is not None:
        return Connection(
            available=available, messages_on=on, state=ConnectionState.CONNECTED,
            connected_at=user.telegram_linked_at,
        )  # fmt: skip
    latest = db.scalar(
        select(TelegramLinkToken)
        .where(TelegramLinkToken.user_id == user.id)
        .order_by(TelegramLinkToken.created_at.desc(), TelegramLinkToken.id.desc())
        .limit(1)
    )
    unlinked_at = user.telegram_unlinked_at
    if latest is not None and (unlinked_at is None or latest.created_at > unlinked_at):
        if latest.status == TelegramLinkStatus.PENDING:
            if latest.expires_at > now:
                if (
                    latest.opened_at is not None
                    and session is not None
                    and session.id == latest.session_id
                ):
                    return Connection(
                        available=available, messages_on=on,
                        state=ConnectionState.WAITING_FOR_CODE, expires_at=latest.expires_at,
                        tries_left=telegram_codes.CODE_TRIES - latest.code_attempts,
                    )  # fmt: skip
                return Connection(
                    available=available, messages_on=on, state=ConnectionState.PENDING,
                    expires_at=latest.expires_at,
                )  # fmt: skip
            return Connection(available=available, messages_on=on, state=ConnectionState.EXPIRED)
        if latest.status == TelegramLinkStatus.FAILED:
            return Connection(
                available=available, messages_on=on, state=ConnectionState.FAILED,
                wrong_codes=latest.failure_reason == TelegramLinkFailure.WRONG_CODES,
            )  # fmt: skip
    if unlinked_at is not None:
        return Connection(available=available, messages_on=on, state=ConnectionState.DISCONNECTED)
    return Connection(available=available, messages_on=on, state=ConnectionState.NOT_CONNECTED)


def _refuse_while_recently_recovered(db: DbSession, user: User, now: datetime) -> None:
    """After a recovery with a staff code or with a link by email, the account
    connects no new Telegram account for `auth.recovery_telegram_block_days`
    (D-119, PROVISIONAL P-119-20) or `auth.email_reset_telegram_block_days`
    (D-122, P-122-9): someone who got in that way cannot make the account theirs
    for good (D-101 rule 2a) before the owner can notice."""
    if user.bound_telegram_id is not None:
        return  # only its own Telegram account can connect (`_attach`)
    until = recovery_codes.telegram_blocked_until(db, user.id, now)
    if until is not None:
        raise Conflict(
            "telegram_connect_waiting",
            "Your password was reset a few days ago, without Telegram. "
            "You can connect Telegram after the date shown.",
            details={"until": until.isoformat()},
        )


def _prove(
    db: DbSession, user: User, session: Session, password: str | None, now: datetime
) -> None:
    # Imported here: the password code builds on the sign-in code, which
    # imports this module.
    from markx.accounts import passwords

    passwords.prove_it_is_you(db, user, session, password=password, now=now)


def start_link(
    db: DbSession, user: User, session: Session, actor: Actor, *, password: str | None = None
) -> Connection:
    """A new one-time link for the signed-in person. Any earlier link that
    was not used yet stops working. It needs the account's password, or a
    sign-in of the last ten minutes (D-130)."""
    require_linking_available()
    if session.kind != SessionKind.CUSTOMER:
        # Staff powers and personal settings never mix in one session (C.1).
        raise PermissionDenied(
            "customer_session_required", "Sign in with your phone code to connect Telegram."
        )
    ratelimit.hit(f"telegram:link:user:{user.id}", LINKS_PER_ACCOUNT_PER_HOUR, timedelta(hours=1))
    config = get_config()
    user = _lock_user(db, user.id)
    now = _now()
    if user.telegram_id is not None:
        raise Conflict(
            "telegram_already_connected",
            "Your account is already connected to Telegram. Disconnect it first.",
        )
    if recovery_codes.telegram_removal_waits(db, user.id):
        raise Conflict(
            "telegram_removal_waits",
            "Your old Telegram account is still being taken off. Connect another one when that "
            "is done.",
        )
    _refuse_while_recently_recovered(db, user, now)
    _prove(db, user, session, password, now)
    _revoke_pending(db, user.id, now)
    token = new_token()
    expires_at = now + timedelta(minutes=config.telegram_link_ttl_minutes)
    row = TelegramLinkToken(
        user_id=user.id, session_id=session.id, token_hash=token_hash(token),
        created_at=now, expires_at=expires_at,
    )  # fmt: skip
    db.add(row)
    db.flush()
    audit.record_by(
        db, actor, "telegram.link_requested", "user", user.id,
        after={"link_id": str(row.id), "expires_at": expires_at.isoformat()},
    )  # fmt: skip
    return Connection(
        available=True,
        messages_on=_messages_on(),
        state=ConnectionState.PENDING,
        expires_at=expires_at,
        link=f"https://t.me/{config.telegram_bot_username}?start={token}",
    )


def disconnect(db: DbSession, user: User, actor: Actor) -> Connection:
    """Disconnect Telegram and cancel any link not used yet. Always allowed:
    it only ever removes access. Signing in to MarkX never depended on it.

    It stops messages only: `bound_telegram_id`, the Telegram account the
    account belongs to, is kept (D-101, P-101-6), so a stranger who is later
    given the same phone number cannot sign in to this account with their
    own Telegram account."""
    user = _lock_user(db, user.id)
    now = _now()
    _revoke_pending(db, user.id, now)
    if user.telegram_id is not None:
        user.telegram_id = None
        user.telegram_linked_at = None
        user.telegram_unlinked_at = now
        audit.record_by(db, actor, "telegram.unlinked", "user", user.id)
    db.flush()
    return connection_status(db, user, now=now)


# -- attaching a proven Telegram account ----------------------------------------------------


def _why_not(
    db: DbSession, user: User, telegram_id: int, now: datetime
) -> TelegramLinkFailure | None:
    """Why `telegram_id` cannot be connected to the locked `user`, or None.
    Takes the Telegram account's lock."""
    _lock_telegram_account(db, telegram_id)
    if recovery_codes.telegram_removal_waits(db, user.id):
        # Being taken off for good (D-135): it does not come back this way.
        return TelegramLinkFailure.ALREADY_CONNECTED
    if user.telegram_id is not None:
        # The same Telegram account again changes nothing.
        return None if user.telegram_id == telegram_id else TelegramLinkFailure.ALREADY_CONNECTED
    if user.bound_telegram_id is not None and user.bound_telegram_id != telegram_id:
        # The account belongs to another Telegram account, remembered even
        # after "Disconnect Telegram" (D-101, P-101-6). It is never moved to
        # a different one automatically; support decides (F-24).
        return TelegramLinkFailure.ALREADY_CONNECTED
    if (
        user.bound_telegram_id is None
        and recovery_codes.telegram_blocked_until(db, user.id, now) is not None
    ):
        # Recovered with a staff code a few days ago (D-119, P-119-20).
        return TelegramLinkFailure.RECENTLY_RECOVERED
    owner = db.scalar(
        select(User.id).where(
            (User.telegram_id == telegram_id) | (User.bound_telegram_id == telegram_id),
            User.id != user.id,
        )
    )
    # Connected to, or remembered by, another MarkX account.
    return TelegramLinkFailure.TELEGRAM_IN_USE if owner is not None else None


def _attach(
    db: DbSession, user: User, telegram_id: int, now: datetime, actor: Actor, method: str
) -> TelegramLinkFailure | None:
    """Link `telegram_id` to the locked `user`, or say why not. The caller
    holds the user's row lock; this takes the Telegram account's lock."""
    refused = _why_not(db, user, telegram_id, now)
    if refused is not None or user.telegram_id is not None:
        return refused
    try:
        with db.begin_nested():
            user.telegram_id = telegram_id
            user.bound_telegram_id = telegram_id
            user.telegram_linked_at = now
            user.telegram_unlinked_at = None
            user.telegram_refused_at = None
            db.flush()
    except IntegrityError:
        # The unique constraint is the last word, should a link ever bypass
        # the advisory lock.
        db.refresh(user)
        return TelegramLinkFailure.TELEGRAM_IN_USE
    _revoke_pending(db, user.id, now)
    audit.record_by(db, actor, "telegram.linked", "user", user.id, after={"method": method})
    security.tell(db, user, security.TELEGRAM_CONNECTED)
    return None


def link_with_init_data(
    db: DbSession,
    user: User,
    session: Session,
    telegram_id: int,
    actor: Actor,
    *,
    password: str | None = None,
) -> None:
    """The Mini App's way (`POST /me/telegram`): the identity is already
    verified from Telegram's signature. No code: Telegram gives the signed
    data only to the page that is open inside that very Telegram account, so
    there is no link that somebody could pass on. The password or a sign-in
    of the last ten minutes is needed as on the website (D-130)."""
    require_linking_available()
    user = _lock_user(db, user.id)
    now = _now()
    if user.telegram_id is None:
        _prove(db, user, session, password, now)
    failure = _attach(db, user, telegram_id, now, actor, "mini_app")
    if failure is not None:
        # One answer for every reason: whether a Telegram account belongs to
        # someone else is not this caller's business.
        raise Conflict(
            "telegram_already_linked",
            f"This Telegram account cannot be connected to this {BRAND} account.",
        )


def _session_ended(db: DbSession, row: TelegramLinkToken, now: datetime) -> bool:
    session = db.get(Session, row.session_id)
    return (
        session is None
        or session.revoked_at is not None
        or session.expires_at <= now
        or session.idle_expires_at <= now
    )


def _refuse_link(
    db: DbSession, row: TelegramLinkToken, failure: TelegramLinkFailure, now: datetime
) -> None:
    row.status = TelegramLinkStatus.FAILED
    row.failure_reason = failure.value
    row.finished_at = now
    row.telegram_id = None
    db.flush()
    audit.record_by(
        db, Actor(type="user", user_id=row.user_id), "telegram.link_refused", "user", row.user_id,
        after={"link_id": str(row.id), "reason": failure.value},
    )  # fmt: skip


def _open(db: DbSession, token: str, telegram_id: int, now: datetime) -> tuple[Outcome, str | None]:
    """`/start <token>` from `telegram_id`: the link is that Telegram account's
    from now on, and the bot shows it the code. Nothing is connected (F-25,
    D-130). Returns what came of it, and the code to show."""
    digest = token_hash(token)
    owner_id = db.scalar(
        select(TelegramLinkToken.user_id).where(TelegramLinkToken.token_hash == digest)
    )
    if owner_id is None:
        return Outcome.INVALID, None
    # Locks in one order everywhere: the user, then their links. Asking for a
    # new link (or disconnecting) at the moment Telegram confirms the old one
    # then waits instead of deadlocking.
    user = _lock_user(db, owner_id)
    row = db.scalar(
        select(TelegramLinkToken)
        .where(TelegramLinkToken.token_hash == digest)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None or row.status != TelegramLinkStatus.PENDING:
        return Outcome.INVALID, None
    if row.telegram_id is not None and row.telegram_id != telegram_id:
        # Somebody else's already: the first Telegram account to open it.
        return Outcome.INVALID, None
    if row.expires_at <= now:
        return Outcome.EXPIRED, None
    failure: TelegramLinkFailure | None
    if user.status != UserStatus.ACTIVE:
        failure = TelegramLinkFailure.ACCOUNT_INACTIVE
    elif _session_ended(db, row, now):
        failure = TelegramLinkFailure.SESSION_ENDED
    else:
        failure = _why_not(db, user, telegram_id, now)
    if failure is not None:
        # Used up, as a link that connected.
        _refuse_link(db, row, failure, now)
        return Outcome.REFUSED, None
    # Opened again while it waits, it shows the same code again: the bot's
    # answer can be lost on the way.
    if row.opened_at is None:
        row.telegram_id = telegram_id
        row.opened_at = now
        db.flush()
    return Outcome.CODE_SHOWN, telegram_codes.code_for("connect", row.id, telegram_id)


@dataclass(frozen=True, slots=True)
class CodeTyped:
    connection: Connection
    right: bool


def enter_code(db: DbSession, user: User, session: Session, raw: str, actor: Actor) -> CodeTyped:
    """The code from the bot, typed on the account page in the session that
    asked for the link (F-25, D-130). A right one connects the Telegram
    account that opened the link, under every rule checked again now; a wrong
    one is counted, and the fifth ends the link."""
    require_linking_available()
    typed = telegram_codes.read_typed(raw)
    user = _lock_user(db, user.id)
    row = db.scalar(
        select(TelegramLinkToken)
        .where(
            TelegramLinkToken.user_id == user.id,
            TelegramLinkToken.session_id == session.id,
            TelegramLinkToken.status == TelegramLinkStatus.PENDING,
            TelegramLinkToken.opened_at.is_not(None),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    now = _now()
    if row is None or row.expires_at <= now:
        raise Conflict(
            "telegram_code_not_waiting",
            "No code is waited for here any more. Start again with “Connect Telegram”.",
        )
    telegram_id = row.telegram_id
    assert telegram_id is not None
    right = telegram_codes.is_right(typed, "connect", row.id, telegram_id)
    if not right:
        row.code_attempts += 1
        db.flush()
        if row.code_attempts >= telegram_codes.CODE_TRIES:
            _refuse_link(db, row, TelegramLinkFailure.WRONG_CODES, now)
    else:
        failure = (
            TelegramLinkFailure.SESSION_ENDED
            if _session_ended(db, row, now)
            else _attach(db, user, telegram_id, now, actor, "bot_link")
        )
        if failure is not None:
            _refuse_link(db, row, failure, now)
        else:
            # `_attach` ended the account's other links; this one was used.
            row.status = TelegramLinkStatus.CONSUMED
            row.failure_reason = None
            row.finished_at = now
            row.telegram_id = None
            db.flush()
    logger.info("telegram link code typed", extra={"outcome": "right" if right else "wrong"})
    return CodeTyped(connection=connection_status(db, user, session, now=now), right=right)


# -- the webhook ---------------------------------------------------------------------------


class WebhookReply:
    """What the webhook answers Telegram: nothing to do, or one message back
    to the sender's private chat (Telegram's "reply in the webhook response",
    so MarkX itself makes no call to Telegram)."""

    @staticmethod
    def nothing() -> dict[str, Any]:
        return {"ok": True}

    @staticmethod
    def message(
        chat_id: int, text: str, *, reply_markup: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        reply: dict[str, Any] = {"method": "sendMessage", "chat_id": chat_id, "text": text}
        if reply_markup is not None:
            reply["reply_markup"] = reply_markup
        return reply


def _int(value: Any, upper: int) -> int | None:
    # bool is an int in Python; Telegram never sends one for an id.
    if isinstance(value, int) and not isinstance(value, bool) and 0 < value <= upper:
        return value
    return None


def authenticate_webhook(secret_header: str | None, ip: str | None) -> None:
    """Refuse a call that is not from Telegram, before anything is read.
    A webhook that is switched off does not exist."""
    config = get_config()
    if not config.telegram_linking_ready:
        raise NotFound("not_found", "Not Found")
    assert config.telegram_webhook_secret is not None
    expected = config.telegram_webhook_secret.get_secret_value()
    if not secret_header or not constant_time_equal(secret_header, expected):
        logger.warning("telegram webhook refused: missing or wrong secret")
        # Past the limit this raises RateLimited (429) instead.
        ratelimit.hit(
            f"telegram:webhook:refused:{ip or 'unknown'}",
            REFUSED_WEBHOOK_CALLS_PER_HOUR,
            timedelta(hours=1),
        )
        raise NotAuthenticated(
            "telegram_webhook_unauthorized", "This request is not from Telegram."
        )


def _parse(body: bytes) -> dict[str, Any]:
    if len(body) > MAX_UPDATE_BYTES:
        raise AppError("payload_too_large", "The update is too large.", status_code=413)
    try:
        data = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        data = None
    if not isinstance(data, dict) or _int(data.get("update_id"), _MAX_UPDATE_ID) is None:
        raise AppError("telegram_update_invalid", "This is not a Telegram update.", status_code=400)
    return data


def handle_update(db: DbSession, body: bytes) -> dict[str, Any]:
    """One authenticated Telegram update. Returns the webhook's answer.

    `/start` in a private chat from a person links, signs in or opens an
    invitation link (D-093, D-101, D-121); the seller bot's commands and
    buttons (D-102) are answered by `markx.telegram_bot`. Anything else is
    acknowledged and ignored, so Telegram does not send it again and nothing
    changes.

    An update is handled once: its id is stored in the same transaction as
    whatever it changed. A repeated bot update changes nothing and is
    answered with the current state, so an answer lost on the way back to
    Telegram is not lost for good (D-102). That is so for a code as well
    (D-130): the bot is the only place that shows it.
    """
    # Imported here: the bot builds on the accounts package.
    from markx.telegram_bot import service as bot

    data = _parse(body)
    update_id = int(data["update_id"])
    first_time = db.execute(
        pg_insert(TelegramUpdate)
        .values(update_id=update_id)
        .on_conflict_do_nothing(index_elements=[TelegramUpdate.update_id])
        .returning(TelegramUpdate.update_id)
    ).first()
    if first_time is None:
        logger.info("telegram update ignored", extra={"outcome": "duplicate"})
        again = _kept_again(db, data) or _code_again(db, data) or bot.handle(db, data, replay=True)
        return again if again is not None else WebhookReply.nothing()

    _heard_from(bot, data)
    callback = data.get("callback_query")
    if isinstance(callback, dict):
        # F-35's two choices, under the message with the code (D-130).
        from markx.accounts import telegram_sign_in

        if callback.get("data") in ("si:create", "si:email"):
            who = bot._sender_and_chat(callback.get("message"), callback.get("from"))
            if who is None:
                return _ignored("not_a_private_chat_with_a_person")
            answer = telegram_sign_in.choice_from_telegram(db, callback["data"], who[0])
            return answer if answer is not None else _ignored("rate_limited")
        answer = bot.handle(db, data, replay=False)
        return answer if answer is not None else _ignored("not_a_bot_button")

    message = data.get("message")
    if not isinstance(message, dict):
        return _ignored("not_a_message")
    chat, sender, text = message.get("chat"), message.get("from"), message.get("text")
    # A shared phone number carries no text (D-101: signing in with Telegram).
    contact = isinstance(message.get("contact"), dict) and text is None
    if not isinstance(chat, dict) or not isinstance(sender, dict):
        return _ignored("not_a_text_message")
    if not isinstance(text, str) and not contact:
        # A voice message or a photo: only a reply to a question gets an answer (D-172).
        answer = bot.handle(db, data, replay=False)
        return answer if answer is not None else _ignored("not_a_text_message")
    chat_id = _int(chat.get("id"), _MAX_TELEGRAM_ID)
    sender_id = _int(sender.get("id"), _MAX_TELEGRAM_ID)
    if (
        chat.get("type") != "private"
        or sender.get("is_bot") is not False
        or chat_id is None
        or sender_id is None
        or chat_id != sender_id
    ):
        return _ignored("not_a_private_chat_with_a_person")
    # Imported here: the sign-in and invitation modules build on this one.
    from markx.accounts import invitations, telegram_sign_in
    from markx.inside import service as inside
    from markx.orders import number
    from markx.telegram_bot import kept, keyboards

    if contact:
        # An invitation link this Telegram account opened (F-36, D-121)
        # waits for the number; otherwise the number is for a sign-in.
        for_invitation, answer = invitations.contact_from_telegram(db, message, sender_id)
        if not for_invitation:
            # A page inside this Telegram asked for the number (D-202): it says there what came.
            if inside.phone_from_telegram(db, message, sender_id):
                return WebhookReply.nothing()
            # An order waits for it (D-208).
            for_an_order = number.contact_from_telegram(db, message, sender_id)
            if for_an_order is not None:
                return for_an_order
            answer = telegram_sign_in.contact_from_telegram(db, message, sender_id)
        return answer if answer is not None else _ignored("rate_limited")
    assert isinstance(text, str)
    if text in telegram_sign_in.CHOICES:
        # F-35 (D-120): the person's choice when no MarkX account has their
        # Telegram account yet.
        answer = telegram_sign_in.choice_from_telegram(db, text, sender_id)
        return answer if answer is not None else _ignored("rate_limited")
    match = _START.fullmatch(text) if len(text) <= 4096 else None
    if match is None or match.group(1) is None:
        # A seller bot command, or `/start` alone (the commands, for a
        # connected person), D-102.
        answer = bot.handle(db, data, replay=False)
        if answer is not None:
            return answer
    if match is None:
        return _ignored("not_start")
    payload = match.group(1)
    if payload is None:
        return WebhookReply.message(
            chat_id, REPLIES["help"],
            reply_markup={
                "inline_keyboard": [
                    keyboards.start_row(kept.language_of(sender)),
                    [kept.show_button(kept.language_of(sender))],
                ]
            },
        )  # fmt: skip
    if kept.is_mine(payload):
        # An order without an account is kept in this Telegram (D-167).
        try:
            ratelimit.hit(
                f"telegram:kept:tg:{_telegram_ref(sender_id)}",
                ATTEMPTS_PER_TELEGRAM_ACCOUNT_PER_HOUR,
                timedelta(hours=1),
            )
        except RateLimited:
            return _ignored("rate_limited")
        return kept.start(db, payload, sender_id, kept.language_of(sender))
    sign_in = telegram_sign_in.PAYLOAD.fullmatch(payload)
    if sign_in is not None:
        answer = telegram_sign_in.open_from_telegram(db, sign_in.group(1), sender_id)
        return answer if answer is not None else _ignored("rate_limited")
    for_an_order_too = number.PAYLOAD.fullmatch(payload)
    if for_an_order_too is not None:
        # The number of an order is confirmed (D-208).
        answer = number.open_from_telegram(db, for_an_order_too.group(1), sender_id)
        return answer if answer is not None else _ignored("rate_limited")
    invitation = invitations.PAYLOAD.fullmatch(payload)
    if invitation is not None:
        # An invitation link made for this person (F-36, D-121).
        answer = invitations.open_from_telegram(db, invitation.group(1), sender_id)
        return answer if answer is not None else _ignored("rate_limited")

    try:
        ratelimit.hit(
            f"telegram:link:tg:{_telegram_ref(sender_id)}",
            ATTEMPTS_PER_TELEGRAM_ACCOUNT_PER_HOUR,
            timedelta(hours=1),
        )
    except RateLimited:
        return _ignored("rate_limited")
    outcome, code = (
        _open(db, payload, sender_id, _now())
        if _TOKEN.fullmatch(payload)
        else (Outcome.INVALID, None)
    )
    logger.info("telegram link attempt", extra={"outcome": outcome.value})
    if code is not None:
        return telegram_codes.message(chat_id, code, REPLIES[outcome])
    return WebhookReply.message(chat_id, REPLIES[outcome])


def _heard_from(bot: Any, data: dict[str, Any]) -> None:
    """Whoever writes to the bot, or presses a button there, takes its messages again (D-166):
    what Telegram refused before says nothing any more. In a transaction of its own, which
    ends before the answer to the update locks anything."""
    told = data.get("callback_query") or data.get("message")
    if not isinstance(told, dict):
        return
    who = bot._sender_and_chat(told.get("message") or told, told.get("from"))
    if who is None:
        return
    with session_scope() as side:
        side.execute(
            update(User)
            .where(User.bound_telegram_id == who[0], User.telegram_refused_at.is_not(None))
            .values(telegram_refused_at=None)
        )


def _kept_again(db: DbSession, data: dict[str, Any]) -> dict[str, Any] | None:
    from markx.telegram_bot import kept
    from markx.telegram_bot import service as bot

    message = data.get("message")
    who = bot._sender_and_chat(message, message.get("from")) if isinstance(message, dict) else None
    text = message.get("text") if isinstance(message, dict) else None
    match = _START.fullmatch(text) if isinstance(text, str) and len(text) <= 4096 else None
    if who is None or match is None or match.group(1) is None or not kept.is_mine(match.group(1)):
        return None
    assert isinstance(message, dict)
    return kept.start(db, match.group(1), who[0], kept.language_of(message["from"]), replay=True)


def _code_again(db: DbSession, data: dict[str, Any]) -> dict[str, Any] | None:
    """Telegram delivers an update again when it did not get the answer. Where
    that answer was a code which is still waited for, the bot shows the same
    code once more. Only reads: nothing is opened, counted or changed."""
    from markx.accounts import telegram_sign_in
    from markx.orders import number
    from markx.telegram_bot import service as bot

    callback = data.get("callback_query")
    if isinstance(callback, dict):
        if callback.get("data") not in telegram_sign_in.CHOICES:
            return None
        who = bot._sender_and_chat(callback.get("message"), callback.get("from"))
        return telegram_sign_in.code_again(db, who[0]) if who is not None else None
    message = data.get("message")
    if not isinstance(message, dict):
        return None
    who = bot._sender_and_chat(message, message.get("from"))
    if who is None:
        return None
    sender_id, text = who[0], message.get("text")
    if text is None and isinstance(message.get("contact"), dict):
        return telegram_sign_in.code_again(db, sender_id)
    if not isinstance(text, str) or len(text) > 4096:
        return None
    if text in telegram_sign_in.CHOICES:
        return telegram_sign_in.code_again(db, sender_id)
    match = _START.fullmatch(text)
    payload = match.group(1) if match is not None else None
    if payload is None:
        return None
    if telegram_sign_in.PAYLOAD.fullmatch(payload):
        return telegram_sign_in.code_again(db, sender_id)
    if (again := number.PAYLOAD.fullmatch(payload)) is not None:
        return number.open_from_telegram(db, again.group(1), sender_id)
    row = db.scalar(
        select(TelegramLinkToken).where(
            TelegramLinkToken.token_hash == token_hash(payload),
            TelegramLinkToken.status == TelegramLinkStatus.PENDING,
            TelegramLinkToken.telegram_id == sender_id,
            TelegramLinkToken.expires_at > _now(),
        )
    )
    if row is None:
        return None
    code = telegram_codes.code_for("connect", row.id, sender_id)
    return telegram_codes.message(sender_id, code, REPLIES[Outcome.CODE_SHOWN])


def _ignored(why: str) -> dict[str, Any]:
    logger.info("telegram update ignored", extra={"outcome": why})
    return WebhookReply.nothing()
