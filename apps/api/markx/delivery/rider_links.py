"""The link that the rider gets for one delivery (blueprint S-15, D-161): making, finding and
ending it. What the rider sees and does with it is in `markx/rider/service.py`.

Whoever has the link sees where one parcel goes and may say what came of it; nothing else of
MarkX opens with it. The token stands after the "#" of the address, which no browser sends to a
server with the page, and comes to the API in the body of a call: so it stands in no log. It is
derived, never stored (as the handover code, D-044): the shop's page shows it again as long as
the link is open, and a copy of the database reveals nothing.

Every function here is called with the seller order locked, but for the first look by a token.
"""

from __future__ import annotations

import uuid
from datetime import datetime, time, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from markx.core.config import get_config
from markx.core.ids import uuid7
from markx.core.security import keyed_hash
from markx.delivery.models import RIDER_LINK_AT_MOST, RIDER_LINK_HOURS, RiderLink, Shipment

PAGE = "rider"
# Ethiopia keeps UTC+3 all year.
_ADDIS_ABABA = timezone(timedelta(hours=3))


def _works_until(shipment: Shipment, now: datetime) -> datetime:
    """For 72 hours (P-161-1); where the goods were promised later, or travel to another town, until a
    day after that (D-180, PROVISIONAL P-180-4)."""
    until = now + timedelta(hours=max(RIDER_LINK_HOURS, (shipment.promised_hours or 0) + 24))
    if shipment.arrives_on is not None:
        after = datetime.combine(shipment.arrives_on, time.min, _ADDIS_ABABA) + timedelta(days=2)
        until = max(now + timedelta(hours=RIDER_LINK_HOURS), after)
    return min(until, now + timedelta(hours=RIDER_LINK_AT_MOST))


def token(link: RiderLink) -> str:
    return keyed_hash("rider-link-token", str(link.id)).hex()


def address(link: RiderLink) -> str:
    """In Amharic first: the rider changes the language on the page."""
    return f"{get_config().public_origin.rstrip('/')}/am/{PAGE}#{token(link)}"


def _hash(text: str) -> bytes:
    return keyed_hash("rider-link", text)


def make(
    db: Session, shipment: Shipment, *, made_by: str, made_by_user_id: uuid.UUID | None,
    now: datetime,
) -> RiderLink:  # fmt: skip
    """A link for the delivery that is on its way now; it ends the one before."""
    end(db, shipment.id, "replaced", now=now)
    link = RiderLink(
        id=uuid7(), shipment_id=shipment.id, made_by=made_by, made_by_user_id=made_by_user_id,
        created_at=now, expires_at=_works_until(shipment, now), token_hash=b"",
    )  # fmt: skip
    link.token_hash = _hash(token(link))
    db.add(link)
    db.flush()
    return link


def end(db: Session, shipment_id: uuid.UUID, how: str, *, now: datetime) -> bool:
    """The open link of this delivery, if there is one, opens nothing any more."""
    ended = db.execute(
        update(RiderLink)
        .where(RiderLink.shipment_id == shipment_id, RiderLink.ended_at.is_(None))
        .values(ended=how, ended_at=now)
        .returning(RiderLink.id)
    ).all()
    return bool(ended)


def newest(db: Session, shipment_id: uuid.UUID) -> RiderLink | None:
    return db.scalar(
        select(RiderLink)
        .where(RiderLink.shipment_id == shipment_id)
        .order_by(RiderLink.created_at.desc(), RiderLink.id.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )


def by_token(db: Session, text: str) -> RiderLink | None:
    return db.scalar(select(RiderLink).where(RiderLink.token_hash == _hash(text)))


def works(link: RiderLink, now: datetime) -> bool:
    return link.ended_at is None and link.expires_at > now
