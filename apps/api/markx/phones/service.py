"""Which phones say yes to news, and for whom (D-203).

* **An account:** the phone is on for as long as the sign-in in that browser lasts. Whoever signs
  out there, or on every device, or whose sign-in ended, hears nothing there any more, and neither
  does whoever signs in there next, until they say yes themselves.
* **An order without an account** is kept on the phone as it is kept in a Telegram or at an address
  (`kept_orders`, D-167), by whoever has the order's own link, and ends with the order.
* A phone that said yes at another address of the site, or to another key of the server, takes
  nothing: after the day of the domain nobody gets the same news from the old and the new place.
* One setting (`phone.enabled`) switches all of it off.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, and_, delete, exists, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from markx.accounts.models import Session as UserSession
from markx.accounts.models import SessionKind, User
from markx.core import ratelimit, settings_store
from markx.core.config import get_config
from markx.core.errors import AppError, Conflict
from markx.core.ids import uuid7
from markx.notifications.models import Phone
from markx.orders.models import KeptOrder
from markx.phones import crypto, sender

# PROVISIONAL (P-203-2): on so many phones and computers one account hears news; the one that said
# yes longest ago gives way.
PHONES_OF_AN_ACCOUNT = 5
# PROVISIONAL (P-203-3): how often one network may say yes or no in an hour. Many people share one.
A_NETWORK_PER_HOUR = 600  # PROVISIONAL (P-208-7)
# A phone on which nothing is kept any more and nobody is signed in is forgotten after a day.
UNUSED_FOR = timedelta(days=1)


@dataclass(frozen=True, slots=True)
class Given:
    """What the browser gives when its owner says yes."""

    endpoint: str
    point: str
    secret: str


def is_on(db: Session) -> bool:
    return sender.get_key() is not None and settings_store.get_bool(db, "phone.enabled")


def public_key(db: Session) -> str | None:
    """What a browser needs to say yes, or None while no news go to phones."""
    key = sender.get_key()
    return crypto.b64(crypto.public_point(key)) if key is not None and is_on(db) else None


def _this_server() -> tuple[str, str] | None:
    key = sender.get_key()
    return None if key is None else (get_config().public_origin, crypto.key_ref(key))


def _of_this_server() -> ColumnElement[bool]:
    here = _this_server()
    return Phone.id.is_(None) if here is None else and_(
        Phone.origin == here[0], Phone.key_ref == here[1]
    )  # fmt: skip


def _signed_in(now: datetime) -> ColumnElement[bool]:
    return exists().where(
        UserSession.id == Phone.session_id, UserSession.user_id == Phone.user_id,
        UserSession.revoked_at.is_(None), UserSession.expires_at > now,
        UserSession.idle_expires_at > now,
    )  # fmt: skip


def of_account(db: Session, user_id: uuid.UUID, now: datetime | None = None) -> Sequence[Phone]:
    """The phones on which this account hears its news now."""
    if not is_on(db):
        return []
    return db.scalars(
        select(Phone)
        .where(Phone.user_id == user_id, _of_this_server(), _signed_in(now or datetime.now(UTC)))
        .order_by(Phone.said_yes_at, Phone.id)
    ).all()


def of_order(db: Session, kept: KeptOrder) -> Phone | None:
    """The phone on which this order without an account is kept."""
    if kept.phone_id is None or not is_on(db):
        return None
    return db.scalar(select(Phone).where(Phone.id == kept.phone_id, _of_this_server()))


def _checked(given: Given) -> tuple[bytes, bytes]:
    if not sender.is_known(given.endpoint):
        raise AppError("phone_cannot", "This browser cannot show news.")
    try:
        point, secret = (
            crypto.unb64(given.point.rstrip("=")),
            crypto.unb64(given.secret.rstrip("=")),
        )
    except ValueError:
        point, secret = b"", b""
    if not crypto.is_point(point) or len(secret) != crypto.SECRET_BYTES:
        raise AppError("phone_cannot", "This browser cannot show news.")
    return point, secret


def count_network(ip: str | None) -> None:
    ratelimit.hit(f"phones:ip:{ip or 'unknown'}", A_NETWORK_PER_HOUR, timedelta(hours=1))


def _write(db: Session, given: Given, language: str, now: datetime) -> Phone:
    """The row of this browser, new or as it is said now, held until the end."""
    here = _this_server()
    if here is None or not is_on(db):
        raise Conflict("phone_off", "News on the phone are switched off.")
    point, secret = _checked(given)
    said = {
        "point": point, "secret": secret, "language": language, "origin": here[0],
        "key_ref": here[1], "said_yes_at": now,
    }  # fmt: skip
    db.execute(
        insert(Phone)
        .values(id=uuid7(), endpoint=given.endpoint, created_at=now, **said)
        .on_conflict_do_update(index_elements=["endpoint"], set_=said)
    )
    return db.scalars(
        select(Phone)
        .where(Phone.endpoint == given.endpoint)
        .execution_options(populate_existing=True)
    ).one()


def yes_for_account(
    db: Session, user: User, session: UserSession, given: Given, language: str
) -> None:
    """News of this account come to this browser from now on, as long as it is signed in there."""
    if session.kind != SessionKind.CUSTOMER:
        raise Conflict("phone_cannot", "This browser cannot show news.")
    now = datetime.now(UTC)
    phone = _write(db, given, language, now)
    phone.user_id, phone.session_id = user.id, session.id
    db.flush()
    others = db.scalars(
        select(Phone)
        .where(Phone.user_id == user.id, Phone.id != phone.id)
        .order_by(_of_this_server().desc(), _signed_in(now).desc(), Phone.said_yes_at.desc())
        .with_for_update()
    ).all()
    for one in others[PHONES_OF_AN_ACCOUNT - 1 :]:
        one.user_id = one.session_id = None
    db.flush()


def yes_for_order(db: Session, given: Given, language: str) -> Phone:
    """The phone on which an order without an account is kept (`kept.service.keep_on_phone`)."""
    return _write(db, given, language, datetime.now(UTC))


def no(db: Session, user: User, endpoint: str) -> None:
    """No more news of this account on this browser. Orders without an account go on there."""
    db.execute(
        update(Phone)
        .where(Phone.endpoint == endpoint, Phone.user_id == user.id)
        .values(user_id=None, session_id=None)
    )


def is_on_here(db: Session, user: User, endpoint: str) -> bool:
    """Whether news of this account come to this browser."""
    return any(one.endpoint == endpoint for one in of_account(db, user.id))


def moved(db: Session, before: str, given: Given) -> None:
    """The browser itself has changed its address (`pushsubscriptionchange`). Whoever knows the
    address before is that browser: nobody else was ever told it. Nothing is said of whether there
    was one."""
    point, secret = _checked(given)
    row = db.scalar(select(Phone).where(Phone.endpoint == before).with_for_update())
    taken = db.scalar(select(Phone.id).where(Phone.endpoint == given.endpoint))
    here = _this_server()
    if row is None or here is None or (taken is not None and taken != row.id):
        return
    # It said yes to the same key at the same address as before; another one would never fit.
    row.endpoint, row.point, row.secret = given.endpoint, point, secret


def forget(db: Session, phone_ids: Sequence[uuid.UUID]) -> None:
    """They are not reached any more."""
    if phone_ids:
        db.execute(delete(Phone).where(Phone.id.in_(phone_ids)))


def clean_up(db: Session, now: datetime) -> int:
    """The daily clean-up: phones of a sign-in that has ended, with nothing kept on them, and those
    that said yes to another address or key."""
    # Whose sign-in there has ended. An order without an account that is kept there goes on.
    db.execute(
        update(Phone)
        .where(Phone.user_id.is_not(None), ~_signed_in(now))
        .values(user_id=None, session_id=None)
        .execution_options(synchronize_session=False)
    )
    keeps = exists().where(KeptOrder.phone_id == Phone.id, KeptOrder.stopped_at.is_(None))
    idle = and_(Phone.user_id.is_(None), ~keeps)
    if _this_server() is None:
        old: ColumnElement[bool] = idle
    else:
        old = or_(idle, ~_of_this_server())
    gone = db.scalars(
        delete(Phone).where(old, Phone.said_yes_at < now - UNUSED_FOR).returning(Phone.id)
    ).all()
    return len(gone)
