"""The buyer who cannot show the code (D-183).

Somebody loses the phone while the order is on its way: only its page has the code, and the shop and
the rider can end the order with nothing else. Then staff call the buyer, ask for what only the
buyer knows (the name, the goods, the place), and write down whom they reached and at which number.
From then on the order counts as handed over, exactly as with the code: the buyer has the usual time
to report a problem, the shop can write down the payment, and the fee follows as always.

Only for goods that are on their way, wait at the shop to be picked up, or whose delivery failed.
Never by somebody who belongs to this shop or ordered it (D-098), and only with the staff password
typed once more: this stands in the place of the code.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.accounts import service as accounts
from markx.accounts.models import User
from markx.audit import service as audit
from markx.audit.service import Actor
from markx.core.errors import Conflict, PermissionDenied
from markx.core.security import verify_password
from markx.delivery.models import DeliveryMode, Shipment
from markx.orders import aftercare, service
from markx.orders.models import PhoneConfirmation, SellerOrder
from markx.orders.status import may_be_confirmed_by_phone
from markx.teams import staff_keys

REASON = "confirmed_by_phone"


def _prove(db: Session, staff: User, password: str, ip: str | None) -> None:
    """The staff password once more. A wrong one counts like a wrong sign-in to the staff area, and is
    remembered although the request fails."""
    staff_keys.count_try(ip)
    member = staff_keys.locked(db, staff)
    now = datetime.now(UTC)
    accounts.refuse_locked_staff(member, now)
    if not verify_password(member.password_hash, password):
        accounts.staff_step_failed(db, member, staff, ip, now)
        raise PermissionDenied("staff_password_wrong", "That is not your staff password.")


def confirm(
    db: Session,
    actor: Actor,
    staff: User,
    seller_order_id: uuid.UUID,
    *,
    reached: str,
    phone: str,
    password: str,
    now: datetime | None = None,
) -> SellerOrder:
    """The buyer has confirmed by phone. Pressed again, after an answer that was lost, it changes
    nothing."""
    _prove(db, staff, password, actor.ip)
    part = service._lock_seller_order(db, seller_order_id)
    service._refuse_staff_conflict(db, actor, part, "order.confirm_by_phone")
    if db.get(PhoneConfirmation, part.id) is not None:
        return part
    mode = db.scalar(select(Shipment.mode).where(Shipment.seller_order_id == part.id))
    if not may_be_confirmed_by_phone(part.status, collected=mode == DeliveryMode.SHOP_COLLECTION):
        raise Conflict(
            "order_not_to_be_confirmed_by_phone",
            "Only an order that is on its way, that waits to be picked up, or whose delivery "
            "failed can be confirmed by phone.",
        )
    order, now = service._parent(db, part), now or service._now()
    phone = " ".join(phone.split())
    digits = phone.replace(" ", "")
    of_the_order = {
        str(order.address_snapshot.get(key) or "")[-9:]: name
        for key, name in (("phone", "first"), ("phone2", "second"))
    }
    before = part.status
    db.add(
        PhoneConfirmation(
            seller_order_id=part.id, reached=" ".join(reached.split()), phone=phone,
            confirmed_by_user_id=actor.user_id, confirmed_at=now, status_before=before,
        )
    )  # fmt: skip
    aftercare.handed_over_by_staff(db, part, actor.user_id, now, reason=REASON)
    # The log says which number it was, and never the number itself (D-133).
    audit.record_by(
        db, actor, "order.confirm_by_phone", "seller_order", part.id,
        before={"status": before},
        after={"number": of_the_order.get(digits[-9:], "another"), "ends_in": digits[-4:]},
    )  # fmt: skip
    service._notify_buyer(db, part, order, "order.confirmed_by_phone")
    service._notify_seller(db, part, order, "order.confirmed_by_phone_for_seller")
    return part
