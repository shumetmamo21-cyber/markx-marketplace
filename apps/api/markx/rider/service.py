"""What the rider sees and does with the link of one delivery (blueprint S-15, D-161).

The rider has no account. The link opens one parcel while it is on its way: what to take, where
to bring it, what is to be paid at the door; and two answers, "Handed over", with the six
digits that the buyer says, and "It did not work", with a reason. Both do what the shop's own
buttons do (`confirm_delivery`, `delivery_failed`), and the history says that it was the rider.
The rider writes down no payment (PROVISIONAL P-161-2).

**What was done once is never done twice.** The answer to a press may be lost on the way, and
the rider presses again: whoever asks with a link that has done its work is told how the
delivery stands, and nothing moves. A wrong code that is sent once more with the number of the
same press is not counted again.

**Nothing about the buyer** is given out once the delivery has ended, or the link. A link that
another one replaced, that the shop ended or whose time is over gets the same answer as one
that never was.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.accounts.deps import Principal
from markx.accounts.permissions import SellerCapability, seller_can
from markx.audit.service import Actor, record_by
from markx.core import ratelimit
from markx.core.brand import BRAND
from markx.core.errors import Conflict, NotFound, PermissionDenied
from markx.core.security import constant_time_equal, keyed_hash
from markx.delivery import rider_links
from markx.delivery.models import MAX_HANDOVER_ATTEMPTS, DeliveryMode, RiderLink, Shipment
from markx.images import gate_photos
from markx.notifications import texts
from markx.orders import service
from markx.orders.models import ActorType, Order, OrderItem, SellerOrder, SellerOrderStatus
from markx.payments.models import PaymentIntent
from markx.sellers.models import Seller, SellerMember, Store

# Why it did not work, in the words of the page (`reasonText` in the web app).
Reason = Literal[
    "rider_nobody_there", "rider_wrong_address", "rider_not_wanted", "rider_something_else"
]
# A page that is looked at again and again, and nobody's search for a link that works.
LOOKS_IN_AN_HOUR = 300
UNKNOWN_LINKS_IN_AN_HOUR = 120


def _now() -> datetime:
    return datetime.now(UTC)


def link_ended() -> NotFound:
    """One answer for every link that opens nothing, whatever the reason."""
    return NotFound("rider_link_ended", "This link does not work any more. Ask the shop.")


# -- the rider ---------------------------------------------------------------------------------


def _open(
    db: Session, token: str, ip: str | None, now: datetime
) -> tuple[RiderLink, SellerOrder, Shipment]:
    """The link with its delivery, locked in the order of every other action: the seller
    order, its shipment, then the link."""
    found = rider_links.by_token(db, token)
    if found is None:
        ratelimit.hit(
            f"rider-link:unknown:{ip or 'unknown'}", UNKNOWN_LINKS_IN_AN_HOUR, timedelta(hours=1)
        )
        raise link_ended()
    ratelimit.hit(f"rider-link:{found.id}", LOOKS_IN_AN_HOUR, timedelta(hours=1))
    part_id = db.scalar(select(Shipment.seller_order_id).where(Shipment.id == found.shipment_id))
    assert part_id is not None
    seller_order = service._lock_seller_order(db, part_id)
    shipment = service._shipment(db, seller_order)
    link = db.get_one(RiderLink, found.id, populate_existing=True)
    if link.expires_at <= now or link.ended in ("replaced", "withdrawn"):
        raise link_ended()
    return link, seller_order, shipment


def _view(
    db: Session, link: RiderLink, seller_order: SellerOrder, shipment: Shipment, language: str
) -> dict[str, Any]:
    seller = db.get_one(Seller, seller_order.seller_id)
    store = db.scalar(select(Store.name).where(Store.seller_id == seller.id)) or ""
    order = db.get_one(Order, seller_order.order_id)
    out: dict[str, Any] = {
        "state": link.ended or "open",
        "order_code": order.code,
        "shop": {"name": store, "phone": seller.contact_phone},
        "expires_at": link.expires_at,
        "delivery": None,
    }
    if link.ended is not None or seller_order.status != SellerOrderStatus.OUT_FOR_DELIVERY:
        return out
    intent = db.scalars(
        select(PaymentIntent)
        .where(PaymentIntent.seller_order_id == seller_order.id)
        .order_by(PaymentIntent.created_at.desc())
        .limit(1)
    ).one()
    items = db.scalars(
        select(OrderItem).where(OrderItem.seller_order_id == seller_order.id).order_by(OrderItem.id)
    )
    address: dict[str, Any] = order.address_snapshot
    other = "en" if language == "am" else "am"
    out["delivery"] = {
        "items": [
            {
                "title": getattr(item, f"title_{language}") or getattr(item, f"title_{other}"),
                "variant_label": getattr(item, f"variant_label_{language}")
                or getattr(item, f"variant_label_{other}"),
                "quantity": item.quantity,
                "unit": item.unit,
            }
            for item in items
        ],
        # Both numbers that the buyer gave (P-161-4), and since D-164 the point on the map.
        "buyer": {
            "name": address.get("recipient_name"), "phone": address.get("phone"),
            "phone2": address.get("phone2"),
        },
        "area": address.get(f"area_name_{language}") or address.get(f"area_name_{other}"),
        "zone": address.get(f"zone_name_{language}") or address.get(f"zone_name_{other}"),
        "landmark": address.get("landmark"),
        "notes": address.get("driver_notes"),
        "place": {"latitude": address["latitude"], "longitude": address["longitude"]}
        if address.get("latitude") is not None and address.get("longitude") is not None
        else None,
        "has_gate_photo": gate_photos.visible_to_shop(seller_order, order, shipment),
        "paid": seller_order.paid_at is not None,
        "to_pay_santim": 0 if seller_order.paid_at is not None else seller_order.total_santim,
        "payment_method": intent.method,
        "payment_reference": intent.reference,
        "attempts_left": MAX_HANDOVER_ATTEMPTS - shipment.handover_attempts,
    }  # fmt: skip
    return out


def look(
    db: Session, token: str, *, ip: str | None, language: str, viewer: Principal | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:  # fmt: skip
    """`viewer`: whoever is signed in on this phone. The shop reads whether its rider has opened
    the link; that it looked itself, or MarkX's staff did, says nothing about that."""
    now = now or _now()
    link, seller_order, shipment = _open(db, token, ip, now)
    ours = viewer is not None and (
        viewer.is_staff_session
        or db.scalar(
            select(SellerMember.id).where(
                SellerMember.seller_id == seller_order.seller_id,
                SellerMember.user_id == viewer.user.id,
                SellerMember.is_active,
            )
        )
        is not None
    )
    if link.opened_at is None and link.ended_at is None and not ours:
        link.opened_at = now
        db.flush()
    return _view(db, link, seller_order, shipment, language)


def gate_photo(db: Session, token: str, *, ip: str | None, now: datetime | None = None) -> bytes:
    """The photo of the gate, while the parcel is on its way."""
    link, seller_order, shipment = _open(db, token, ip, now or _now())
    order = db.get_one(Order, seller_order.order_id)
    if link.ended is not None:
        raise link_ended()
    return gate_photos.for_the_rider(db, seller_order, order, shipment, link.id)


def hand_over(
    db: Session, token: str, *, code: str, press: uuid.UUID, ip: str | None, language: str,
    now: datetime | None = None,
) -> dict[str, Any]:  # fmt: skip
    """The buyer says the six digits, the rider types them: exactly what it does when the shop
    types them. Wrong ones count together with the shop's."""
    now = now or _now()
    link, seller_order, shipment = _open(db, token, ip, now)
    if link.ended is None:
        this_try = keyed_hash("rider-wrong-code", str(link.id), str(press), code.strip())
        if link.last_try is not None and constant_time_equal(link.last_try, this_try):
            _wrong_again(shipment)
        # Kept with the count, which `confirm_delivery` commits when the code is wrong.
        link.last_try = this_try
        service.confirm_delivery(
            db, seller_order, code=code, actor_type=ActorType.RIDER, actor_user_id=None, now=now
        )
        _done(db, link, seller_order, "handed_over", "order.rider_handed_over_for_seller")
    return _view(db, link, seller_order, shipment, language)


def _wrong_again(shipment: Shipment) -> None:
    """The answer to this very press was lost: it is given once more, and nothing is counted."""
    left = MAX_HANDOVER_ATTEMPTS - shipment.handover_attempts
    if left <= 0:
        raise Conflict(
            "handover_code_locked", f"Too many wrong codes. Ask {BRAND} to issue the buyer a new code.",
            details={"attempts_left": 0},
        )  # fmt: skip
    raise Conflict(
        "handover_code_wrong", "That is not the buyer's code.", details={"attempts_left": left}
    )


def did_not_work(
    db: Session, token: str, *, reason: Reason, ip: str | None, language: str,
    now: datetime | None = None,
) -> dict[str, Any]:  # fmt: skip
    """As the shop's own "Delivery failed"; the shop hears of it at once."""
    now = now or _now()
    link, seller_order, shipment = _open(db, token, ip, now)
    if link.ended is None:
        service.delivery_failed(
            db, seller_order, reason=reason, actor_type=ActorType.RIDER, actor_user_id=None, now=now
        )
        _done(db, link, seller_order, "not_delivered", "order.rider_did_not_deliver_for_seller")
    return _view(db, link, seller_order, shipment, language)


def _done(db: Session, link: RiderLink, seller_order: SellerOrder, how: str, template: str) -> None:
    """The move itself has ended the link (`_track`); here stands what the rider did."""
    db.refresh(link)
    link.ended = how
    db.flush()
    service._notify_seller(db, seller_order, service._parent(db, seller_order), template)


# -- the shop, and staff -----------------------------------------------------------------------


def _shown(link: RiderLink | None, store: str, code: str, now: datetime) -> dict[str, Any]:
    """The link as whoever passes it on sees it. Its words name no buyer."""
    if link is None:
        return {"state": "none", "url": None, "words": None, "expires_at": None, "opened_at": None}
    open_ = rider_links.works(link, now)
    return {
        "state": "open" if open_ else link.ended or "expired",
        "url": rider_links.address(link) if open_ else None,
        "words": texts.words_for_the_rider(store, code) if open_ else None,
        "expires_at": link.expires_at,
        "opened_at": link.opened_at,
    }


def _store_and_code(db: Session, seller_order: SellerOrder) -> tuple[str, str]:
    store = db.scalar(select(Store.name).where(Store.seller_id == seller_order.seller_id)) or ""
    code = db.scalar(select(Order.code).where(Order.id == seller_order.order_id)) or ""
    return store, code


def _of_the_shop(
    db: Session, seller: Seller, member: SellerMember, seller_order_id: uuid.UUID
) -> tuple[SellerOrder, Shipment]:
    """Whoever has the link sees how to reach the buyer: so only roles that may see that."""
    if not seller_can(member.role, SellerCapability.SEE_BUYER_CONTACT):
        raise PermissionDenied("permission_denied", "Your role in this store does not allow this.")
    seller_order = service._own_seller_order(db, seller, member, seller_order_id)
    return seller_order, service._shipment(db, seller_order)


def shop_link(
    db: Session, seller: Seller, member: SellerMember, seller_order_id: uuid.UUID,
    now: datetime | None = None,
) -> dict[str, Any]:  # fmt: skip
    seller_order, shipment = _of_the_shop(db, seller, member, seller_order_id)
    link = rider_links.newest(db, shipment.id)
    return _shown(link, *_store_and_code(db, seller_order), now or _now())


def shop_new_link(
    db: Session, actor: Actor, seller: Seller, member: SellerMember, seller_order_id: uuid.UUID,
    now: datetime | None = None,
) -> dict[str, Any]:  # fmt: skip
    """Another link for a parcel that is on its way: the one before ends."""
    now = now or _now()
    seller_order, shipment = _of_the_shop(db, seller, member, seller_order_id)
    if seller_order.status != SellerOrderStatus.OUT_FOR_DELIVERY or shipment.mode in (
        DeliveryMode.SHOP_COLLECTION, DeliveryMode.DIGITAL, DeliveryMode.TRANSPORT,
    ):  # fmt: skip
        raise Conflict("order_not_on_its_way", "This order is not on its way with a rider.")
    link = rider_links.make(db, shipment, made_by="seller", made_by_user_id=member.user_id, now=now)
    record_by(db, actor, "rider_link.made", "seller_order", seller_order.id)
    return _shown(link, *_store_and_code(db, seller_order), now)


def shop_end_link(
    db: Session, actor: Actor, seller: Seller, member: SellerMember, seller_order_id: uuid.UUID,
    now: datetime | None = None,
) -> dict[str, Any]:  # fmt: skip
    now = now or _now()
    seller_order, shipment = _of_the_shop(db, seller, member, seller_order_id)
    if rider_links.end(db, shipment.id, "withdrawn", now=now):
        record_by(db, actor, "rider_link.ended", "seller_order", seller_order.id)
    link = rider_links.newest(db, shipment.id)
    return _shown(link, *_store_and_code(db, seller_order), now)


def staff_link(
    db: Session, actor: Actor, seller_order_id: uuid.UUID, now: datetime | None = None
) -> dict[str, Any]:
    """For staff who sent the parcel and pass the link on themselves (PROVISIONAL P-161-3):
    shown when they ask for it, and written down."""
    seller_order = service._lock_seller_order(db, seller_order_id)
    service._refuse_staff_conflict(db, actor, seller_order, "rider_link.shown")
    shipment = service._shipment(db, seller_order)
    out = _shown(
        rider_links.newest(db, shipment.id), *_store_and_code(db, seller_order), now or _now()
    )
    if out["url"] is not None:
        record_by(db, actor, "rider_link.shown", "seller_order", seller_order.id)
    return out
