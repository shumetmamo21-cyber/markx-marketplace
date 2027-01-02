"""Routes for saying no to somebody (D-216).

`/hidden...`                               what one person does not want to see, signed in or not
`/seller/{seller_id}/buyers-refused...`    from whom a shop takes no orders (owner and managers)
`/admin/buyers-refused`                    what staff look at
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response

from markx.accounts import browsers
from markx.accounts.deps import (
    OptionalPrincipal,
    Principal,
    SellerContext,
    require_seller,
    require_staff,
)
from markx.accounts.models import SessionKind
from markx.accounts.permissions import SellerCapability, StaffCapability
from markx.core import cookies, ratelimit
from markx.core.errors import PermissionDenied, ValidationFailed
from markx.core.http import Db, client_ip
from markx.core.schemas import Ok
from markx.orders import number
from markx.orders import service as order_service
from markx.orders.models import Cart
from markx.saying_no import hidden, service
from markx.saying_no.hidden import Owner
from markx.saying_no.schemas import (
    ConfirmedNumbersIn,
    HiddenOut,
    HideShopIn,
    HideWriterIn,
    RefuseBuyerIn,
    SayingNoOut,
    ShopHiddenOut,
    ToLookAtOut,
    WhomOut,
)

router = APIRouter(prefix="/hidden", tags=["hidden"])
seller_router = APIRouter(
    prefix="/seller/{seller_id}/buyers-refused", tags=["seller: buyers refused"]
)
admin_router = APIRouter(prefix="/admin/buyers-refused", tags=["admin: buyers refused"])

Lang = Annotated[str, Query(pattern="^(am|en)$")]
# Owner and managers: whoever may run the shop's page (the founder's words, D-216).
Runs = Annotated[SellerContext, Depends(require_seller(SellerCapability.EDIT_STORE))]
Handler = Annotated[Principal, Depends(require_staff(StaffCapability.HANDLE_CASES))]

HIDES_PER_ADDRESS_PER_HOUR = 240


def _owner(
    request: Request, response: Response, principal: Principal | None, db: Db, *, make: bool
) -> Owner | None:
    """The account, or this browser; none where nothing was hidden here yet and nothing is now."""
    if principal is not None:
        if principal.session.kind == SessionKind.STAFF:
            raise PermissionDenied("customer_session_required", "Staff see everything.")
        return Owner(user_id=principal.user.id)
    token = browsers.presented(cookies.read(request, "browser"))
    if not make:
        return Owner(browser_hash=hidden.browser_ref(token)) if token is not None else None
    kept = browsers.kept_days(db) * 24 * 3600
    token = token or browsers.new_token()
    cookies.put(response, "browser", token, max_age=kept)
    # By it the site and the API know that this browser has hidden something (`hidden.py`).
    cookies.put(response, "hides", "1", max_age=kept)
    return Owner(browser_hash=hidden.browser_ref(token))


def _limit(request: Request) -> None:
    ratelimit.hit(
        f"hide:ip:{client_ip(request) or 'unknown'}", HIDES_PER_ADDRESS_PER_HOUR, timedelta(hours=1)
    )


def _cart(request: Request, principal: Principal | None, db: Db) -> Cart | None:
    if principal is not None:
        return order_service.user_cart(db, principal.user.id, create=False)
    token = cookies.read(request, "cart")
    return order_service.cart_for_token(db, token) if token else None


@router.get("", response_model=HiddenOut)
def what_is_hidden(
    request: Request, response: Response, principal: OptionalPrincipal, db: Db, lang: Lang = "am"
) -> HiddenOut:
    """The shops and the people whom this person has hidden, to bring them back."""
    owner = _owner(request, response, principal, db, make=False)
    return HiddenOut.model_validate(
        service.everything(db, owner, lang) if owner is not None else {"shops": [], "people": []}
    )


@router.post("/shops", response_model=ShopHiddenOut)
def hide_a_shop(
    body: HideShopIn, request: Request, response: Response, principal: OptionalPrincipal, db: Db
) -> ShopHiddenOut:
    """Its goods, offers and page are gone for this person, everywhere. Signed in or not."""
    _limit(request)
    owner = _owner(request, response, principal, db, make=True)
    assert owner is not None
    out = service.hide_shop(db, owner, body.store_slug, _cart(request, principal, db))
    return ShopHiddenOut(out_of_the_cart=out)


@router.delete("/shops/{slug}", response_model=Ok)
def bring_a_shop_back(
    slug: str, request: Request, response: Response, principal: OptionalPrincipal, db: Db
) -> Ok:
    owner = _owner(request, response, principal, db, make=False)
    if owner is not None:
        service.bring_shop_back(db, owner, slug)
    return Ok()


@router.post("/people", response_model=Ok)
def hide_a_person(
    body: HideWriterIn, request: Request, response: Response, principal: OptionalPrincipal, db: Db
) -> Ok:
    """Nothing more from whoever wrote this review or asked this question. Nobody learns who it is."""
    _limit(request)
    owner = _owner(request, response, principal, db, make=True)
    assert owner is not None
    service.hide_writer(db, owner, review_id=body.review_id, question_id=body.question_id)
    return Ok()


@router.delete("/{hidden_id}", response_model=Ok)
def bring_back(
    hidden_id: uuid.UUID, request: Request, response: Response, principal: OptionalPrincipal, db: Db
) -> Ok:
    owner = _owner(request, response, principal, db, make=False)
    if owner is not None:
        service.bring_back(db, owner, hidden_id)
    return Ok()


def _of_shop(db: Db, context: SellerContext) -> SayingNoOut:
    return SayingNoOut.model_validate(
        {
            "buyers": service.of_shop(db, context.seller.id),
            "confirmed_number_from_santim": context.seller.confirmed_number_from_santim,
            "can_confirm_numbers": number.available(),
        }
    )


@seller_router.get("", response_model=SayingNoOut)
def buyers_refused(context: Runs, db: Db) -> SayingNoOut:
    """From whom this shop takes no orders, and when it wants a confirmed phone number."""
    return _of_shop(db, context)


@seller_router.get("/whom", response_model=WhomOut)
def whom_is_it(
    context: Runs,
    db: Db,
    seller_order_id: uuid.UUID | None = None,
    question_id: uuid.UUID | None = None,
) -> WhomOut:
    """Whoever placed this order or asked this question, before the shop says no to them."""
    if (seller_order_id is None) == (question_id is None):
        raise ValidationFailed("validation_failed", "Name one order or one question.")
    return WhomOut.model_validate(
        service.whom(
            db, context.seller.id, seller_order_id=seller_order_id, question_id=question_id
        )
    )


@seller_router.post("", response_model=SayingNoOut)
def refuse_a_buyer(body: RefuseBuyerIn, context: Runs, request: Request, db: Db) -> SayingNoOut:
    """Take no more orders and questions from whoever placed this order, or asked this. What is open goes
    on; the buyer is not told, and reads it when they order here again."""
    service.refuse(
        db, context.principal.actor(request), context.seller, seller_order_id=body.seller_order_id,
        question_id=body.question_id,
    )  # fmt: skip
    return _of_shop(db, context)


@seller_router.delete("/{refusal_id}", response_model=SayingNoOut)
def take_a_buyer_again(
    refusal_id: uuid.UUID, context: Runs, request: Request, db: Db
) -> SayingNoOut:
    service.take_back(db, context.principal.actor(request), context.seller, refusal_id)
    db.flush()
    return _of_shop(db, context)


@seller_router.put("/confirmed-numbers", response_model=SayingNoOut)
def only_confirmed_numbers(
    body: ConfirmedNumbersIn, context: Runs, request: Request, db: Db
) -> SayingNoOut:
    """From which sum on this shop takes only orders with a phone number that Telegram confirmed."""
    service.say_from_when(db, context.principal.actor(request), context.seller, body.from_santim)
    db.flush()
    return _of_shop(db, context)


@admin_router.get("", response_model=ToLookAtOut)
def to_look_at(_staff: Handler, db: Db) -> ToLookAtOut:
    """Buyers whom several shops have shut out, and shops that shut out many. Nothing follows from it by
    itself."""
    return ToLookAtOut.model_validate(service.for_staff(db, datetime.now(UTC)))
