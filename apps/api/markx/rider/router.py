"""Routes for the rider of one delivery (S-15, D-161), without an account:

`/rider/look`            the delivery behind a link
`/rider/gate-photo`      the photo of the buyer's gate
`/rider/handed-over`     the buyer's six digits
`/rider/did-not-work`    why it did not work

and for whoever passes the link on: `/seller/{seller_id}/orders/{id}/rider-link` (see it, make
another, end it) and `/admin/orders/seller-orders/{id}/rider-link` (see it).

The rider's routes take the link's token in the body, and nothing else of MarkX looks at it: the address
of a request stands in logs, its body does not.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response

from markx.accounts.deps import (
    Principal,
    SellerContext,
    get_optional_principal,
    require_seller,
    require_staff,
)
from markx.accounts.permissions import SellerCapability, StaffCapability
from markx.core.errors import PermissionDenied
from markx.core.http import Db, client_ip
from markx.rider import service as rider
from markx.rider.schemas import (
    RiderDidNotWorkIn,
    RiderHandedOverIn,
    RiderIn,
    RiderLinkOut,
    RiderViewOut,
)

router = APIRouter(prefix="/rider", tags=["rider"])
seller_router = APIRouter(prefix="/seller/{seller_id}", tags=["seller: orders"])
admin_router = APIRouter(prefix="/admin/orders", tags=["admin: orders"])


def _who_looks(request: Request, db: Db) -> Principal | None:
    """Whoever is signed in on this phone. The link opens without an account, so a sign-in
    that is not in order counts as nobody's and stops no rider."""
    try:
        return get_optional_principal(request, db)
    except PermissionDenied:
        return None


Viewer = Annotated[Principal | None, Depends(_who_looks)]
LangQuery = Annotated[str, Query(pattern="^(am|en)$")]
OrderIntervener = Annotated[Principal, Depends(require_staff(StaffCapability.INTERVENE_IN_ORDERS))]
# Whoever passes the link on sees where the parcel goes.
ContactHandler = Annotated[
    SellerContext, Depends(require_seller(SellerCapability.SEE_BUYER_CONTACT))
]


@router.post("/look", response_model=RiderViewOut)
def look(
    body: RiderIn, request: Request, db: Db, viewer: Viewer, lang: LangQuery = "am"
) -> RiderViewOut:
    """The delivery, while the parcel is on its way; afterwards only what came of it."""
    return RiderViewOut.model_validate(
        rider.look(db, body.token, ip=client_ip(request), language=lang, viewer=viewer)
    )


@router.post("/gate-photo", response_class=Response)
def gate_photo(body: RiderIn, request: Request, db: Db) -> Response:
    """The photo of the gate itself, while the parcel is on its way. Nobody keeps a copy."""
    data = rider.gate_photo(db, body.token, ip=client_ip(request))
    return Response(content=data, media_type="image/webp", headers={"Cache-Control": "no-store"})


@router.post("/handed-over", response_model=RiderViewOut)
def handed_over(
    body: RiderHandedOverIn, request: Request, db: Db, lang: LangQuery = "am"
) -> RiderViewOut:
    """The code that the buyer says at the door: the same as when the shop types it. Asked once
    more after it was done, it says so and does nothing."""
    return RiderViewOut.model_validate(
        rider.hand_over(
            db, body.token, code=body.code, press=body.press, ip=client_ip(request), language=lang
        )
    )


@router.post("/did-not-work", response_model=RiderViewOut)
def did_not_work(
    body: RiderDidNotWorkIn, request: Request, db: Db, lang: LangQuery = "am"
) -> RiderViewOut:
    """The shop hears of it at once, and decides whether to send the parcel again."""
    return RiderViewOut.model_validate(
        rider.did_not_work(db, body.token, reason=body.reason, ip=client_ip(request), language=lang)
    )


# -- whoever passes the link on ------------------------------------------------------------


@seller_router.get("/orders/{seller_order_id}/rider-link", response_model=RiderLinkOut)
def seller_order_rider_link(
    seller_order_id: uuid.UUID, context: ContactHandler, db: Db
) -> RiderLinkOut:
    """The link with which the rider sees this one delivery (S-15, D-161), to be passed on: for
    the roles that see how to reach the buyer. `state` says whether it works."""
    return RiderLinkOut.model_validate(
        rider.shop_link(db, context.seller, context.member, seller_order_id)
    )


@seller_router.post(
    "/orders/{seller_order_id}/rider-link", response_model=RiderLinkOut, status_code=201
)
def make_seller_order_rider_link(
    seller_order_id: uuid.UUID, context: ContactHandler, request: Request, db: Db
) -> RiderLinkOut:
    """Another link for a parcel that is on its way; the one before ends at once."""
    return RiderLinkOut.model_validate(
        rider.shop_new_link(
            db, context.principal.actor(request), context.seller, context.member, seller_order_id
        )
    )


@seller_router.delete("/orders/{seller_order_id}/rider-link", response_model=RiderLinkOut)
def end_seller_order_rider_link(
    seller_order_id: uuid.UUID, context: ContactHandler, request: Request, db: Db
) -> RiderLinkOut:
    """The link opens nothing any more; the delivery goes on without it."""
    return RiderLinkOut.model_validate(
        rider.shop_end_link(
            db, context.principal.actor(request), context.seller, context.member, seller_order_id
        )
    )


@admin_router.post("/seller-orders/{seller_order_id}/rider-link", response_model=RiderLinkOut)
def staff_see_the_rider_link(
    seller_order_id: uuid.UUID, staff: OrderIntervener, request: Request, db: Db
) -> RiderLinkOut:
    """The link for the rider of a parcel that is on its way, for staff who pass it on
    themselves (D-161). It makes none; who saw it is written down."""
    return RiderLinkOut.model_validate(rider.staff_link(db, staff.actor(request), seller_order_id))
