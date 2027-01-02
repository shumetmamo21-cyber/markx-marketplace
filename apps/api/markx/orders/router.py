"""Cart, checkout and order routes (blueprint F.5).

`/cart...`                       the server-side cart, for a signed-in buyer
                                 or an anonymous visitor
`/checkout...`                   the priced review step and placing the order
`/checkout/guest...`             the same for a guest, who gets the secure
                                 tracking link (C-07, D-108), and may keep it
                                 in Telegram or by email (D-167)
`/me/orders...`                  the buyer's own orders
`/seller/{seller_id}/orders...`  one seller's part of orders, scoped by
                                 `require_seller`
`/admin/orders...`               the staff orders desk: find an order, dispatch
                                 a parcel, issue the buyer a new handover code
"""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from sqlalchemy.orm import Session

from markx.accounts import browsers
from markx.accounts.deps import (
    CurrentPrincipal,
    OptionalPrincipal,
    Principal,
    SellerContext,
    require_seller,
    require_staff,
)
from markx.accounts.models import SessionKind
from markx.accounts.permissions import (
    SellerCapability,
    StaffCapability,
    seller_can,
    staff_can,
)
from markx.audit.service import record_view
from markx.core import cookies, ratelimit, settings_store
from markx.core.brand import BRAND
from markx.core.codes import ORDER_CODE_SAID
from markx.core.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from markx.core.http import Db, client_ip
from markx.core.paging import more
from markx.core.schemas import Ok
from markx.delivery import ways
from markx.kept import service as kept
from markx.orders import aftercare, before, desk, digital, number, selectors, service
from markx.orders.models import MAX_QUANTITY_PER_LINE, Cart, Order
from markx.orders.schemas import (
    AlternativeOut,
    CancelIn,
    CartCountOut,
    CartItemIn,
    CartOut,
    CheckoutIn,
    ConfirmIn,
    DecideReceivedIn,
    DeclineIn,
    DeskOrdersOut,
    DispatchIn,
    DownloadLinkOut,
    EndOrderEmailsIn,
    EndOrderEmailsOut,
    GuestCheckoutIn,
    GuestCheckoutTermsOut,
    GuestDetailsIn,
    GuestOrderAgainIn,
    GuestOrderOut,
    GuestQuoteIn,
    HandoverIn,
    KeepByEmailIn,
    KeepOut,
    LostOrderIn,
    LostOrderWaysOut,
    NotReceivedIn,
    NumberIn,
    NumberLinkIn,
    NumberLinkOut,
    NumberStandingOut,
    OpenProblemOut,
    OrderCountOut,
    OrderOut,
    PaymentClaimIn,
    PaymentProblemIn,
    PaymentRecordIn,
    ProblemIn,
    ProblemMessageIn,
    QuoteIn,
    QuoteOut,
    ReasonIn,
    ReceivedAnswerIn,
    ReorderOut,
    ResolveProblemIn,
    RoomOut,
    SellerCustomerOut,
    SellerOrderOut,
    WithoutSaleListOut,
)
from markx.phones.schemas import PhoneHereIn, PhoneYesIn
from markx.saying_no import refusals
from markx.trust.models import CaseDecision

router = APIRouter()
seller_router = APIRouter(prefix="/seller/{seller_id}", tags=["seller: orders"])
admin_router = APIRouter(prefix="/admin/orders", tags=["admin: orders"])
OrderFinder = Annotated[Principal, Depends(require_staff(StaffCapability.FIND_ORDERS))]
CaseHandler = Annotated[Principal, Depends(require_staff(StaffCapability.HANDLE_CASES))]
OrderIntervener = Annotated[Principal, Depends(require_staff(StaffCapability.INTERVENE_IN_ORDERS))]

CART_COOKIE_DAYS = 30
LangQuery = Annotated[str, Query(pattern="^(am|en)$")]
ZoneQuery = Annotated[str | None, Query(pattern=r"^[a-z][a-z0-9_]{1,59}$")]

OrderHandler = Annotated[SellerContext, Depends(require_seller(SellerCapability.HANDLE_ORDERS))]
ContactViewer = Annotated[
    SellerContext, Depends(require_seller(SellerCapability.SEE_BUYER_CONTACT))
]


def _refuse_staff(principal: Principal | None) -> None:
    # Staff powers and shopping never mix in one session (blueprint C.1): a
    # staff member who shops signs in with a phone code, like anyone.
    if principal is not None and principal.session.kind == SessionKind.STAFF:
        raise PermissionDenied(
            "customer_session_required", f"Sign in with your phone code to shop on {BRAND}."
        )


def require_buyer(principal: CurrentPrincipal) -> Principal:
    _refuse_staff(principal)
    return principal


Buyer = Annotated[Principal, Depends(require_buyer)]


def _cart(
    request: Request, response: Response, principal: Principal | None, db: Db, *, create: bool
) -> Cart | None:
    """The caller's cart: their own if signed in, else the one their cookie
    names. A visitor's cart moves into their own the first time they arrive
    signed in."""
    _refuse_staff(principal)
    token = cookies.read(request, "cart")
    if principal is not None:
        if token:
            service.merge_anonymous_cart(db, principal.user.id, token)
            cookies.drop(response, "cart")
        return service.user_cart(db, principal.user.id, create=create)
    cart = service.cart_for_token(db, token) if token else None
    if cart is None and create:
        cart, token = service.create_anonymous_cart(db)
        cookies.put(response, "cart", token, max_age=CART_COOKIE_DAYS * 24 * 3600)
    return cart


def _browser(request: Request, response: Response, db: Db) -> str:
    """The cookie by which an order without a confirmed number counts for its browser (D-208): that of
    signing in (D-119), made here where there is none yet."""
    token = browsers.presented(cookies.read(request, "browser"))
    if token is None:
        token = browsers.new_token()
        cookies.put(response, "browser", token, max_age=browsers.kept_days(db) * 24 * 3600)
    return token


def _shown(
    request: Request,
    principal: Principal | None,
    db: Db,
    cart: Cart | None,
    lang: str,
    zone: str | None,
) -> dict[str, Any]:
    """The cart, as whoever asks may order it: a shop may take nothing from them (D-216). A number that was
    confirmed in this browser stops nobody here: somebody else of the family may type their own."""
    who = refusals.buyer(
        db, principal.user if principal else None, here=None, now=datetime.now(UTC)
    )
    return selectors.cart_view(db, cart, lang, zone_code=zone, who=who)


# -- cart ------------------------------------------------------------------------


@router.get("/cart", response_model=CartOut, tags=["cart"])
def read_cart(
    request: Request,
    response: Response,
    principal: OptionalPrincipal,
    db: Db,
    zone: ZoneQuery = None,
    lang: LangQuery = "am",
) -> CartOut:
    """The cart with today's prices and stock, and what changed (C-06)."""
    cart = _cart(request, response, principal, db, create=False)
    return CartOut.model_validate(_shown(request, principal, db, cart, lang, zone))


@router.get("/cart/count", response_model=CartCountOut, tags=["cart"])
def count_cart_items(request: Request, principal: OptionalPrincipal, db: Db) -> CartCountOut:
    """How many items the caller's cart holds, for the page header (D-123).
    It only reads: no cart is made, a visitor's cart is not moved and no
    cookie is set, because the page's server asks, not the browser."""
    if principal is not None and principal.session.kind == SessionKind.STAFF:
        return CartCountOut(items=0)  # staff do not shop in a staff session
    return CartCountOut(
        items=service.cart_item_count(
            db, principal.user.id if principal else None, cookies.read(request, "cart")
        )
    )


def _still(db: Db, zone: str | None) -> str | None:
    """The buyer's place for the answer to a change of the cart (D-180): one that MarkX does not have
    any more takes nothing back that was changed."""
    try:
        return ways.place_of(db, zone).zone.code if zone is not None else None
    except NotFound:
        return None


@router.put("/cart/items/{offer_id}", response_model=CartOut, tags=["cart"])
def set_cart_item(
    offer_id: uuid.UUID,
    body: CartItemIn,
    request: Request,
    response: Response,
    principal: OptionalPrincipal,
    db: Db,
    lang: LangQuery = "am",
    zone: ZoneQuery = None,
) -> CartOut:
    cart = _cart(request, response, principal, db, create=True)
    assert cart is not None
    service.set_cart_item(
        db, cart, offer_id, body.quantity,
        note=body.note if "note" in body.model_fields_set else ...,
        keep_larger=body.keep_larger is True,
    )  # fmt: skip
    return CartOut.model_validate(_shown(request, principal, db, cart, lang, _still(db, zone)))


@router.delete("/cart/items/{offer_id}", response_model=CartOut, tags=["cart"])
def remove_cart_item(
    offer_id: uuid.UUID,
    request: Request,
    response: Response,
    principal: OptionalPrincipal,
    db: Db,
    lang: LangQuery = "am",
    zone: ZoneQuery = None,
) -> CartOut:
    cart = _cart(request, response, principal, db, create=False)
    if cart is not None:
        service.remove_cart_item(db, cart, offer_id)
    return CartOut.model_validate(_shown(request, principal, db, cart, lang, _still(db, zone)))


@router.delete("/cart", response_model=CartOut, tags=["cart"])
def clear_cart(
    request: Request,
    response: Response,
    principal: OptionalPrincipal,
    db: Db,
    lang: LangQuery = "am",
    zone: ZoneQuery = None,
) -> CartOut:
    cart = _cart(request, response, principal, db, create=False)
    if cart is not None:
        service.clear_cart(db, cart)
    return CartOut.model_validate(_shown(request, principal, db, cart, lang, _still(db, zone)))


@router.post("/cart/accept-changes", response_model=CartOut, tags=["cart"])
def accept_cart_changes(
    request: Request,
    response: Response,
    principal: OptionalPrincipal,
    db: Db,
    lang: LangQuery = "am",
    zone: ZoneQuery = None,
) -> CartOut:
    """The buyer has seen the new prices and wants to carry on."""
    cart = _cart(request, response, principal, db, create=False)
    if cart is not None:
        service.accept_cart_changes(db, cart)
    return CartOut.model_validate(_shown(request, principal, db, cart, lang, _still(db, zone)))


# -- checkout --------------------------------------------------------------------


def _choices(body: QuoteIn | GuestQuoteIn) -> dict[str, str]:
    return {choice.store_slug: choice.method for choice in body.deliveries}


def _picks_up(body: QuoteIn) -> service.PicksUp | None:
    if body.pick_up is None:
        return None
    return service.picks_up(body.pick_up.recipient_name, body.pick_up.phone)


def _read(body: CheckoutIn | GuestCheckoutIn) -> service.Read | None:
    """What the buyer read of each shop's delivery (D-180)."""
    if body.read is None:
        return None
    return {one.store_slug: (one.fee_santim, one.promised_hours) for one in body.read}


def _goes(body: DispatchIn) -> service.GoesWith:
    return service.GoesWith(**body.model_dump())


@router.post("/checkout/quote", response_model=QuoteOut, tags=["checkout"])
def quote_checkout(
    body: QuoteIn,
    request: Request,
    response: Response,
    buyer: Buyer,
    db: Db,
    lang: LangQuery = "am",
) -> QuoteOut:
    """The review step: every price, fee and total, computed by the server,
    and the notice the buyer reads before placing the order (C-27), in
    `lang`."""
    cart = _cart(request, response, buyer, db, create=True)
    assert cart is not None
    _browser(request, response, db)
    quote = service.build_quote(
        db, buyer.user, cart, address_id=body.address_id, pick_up=_picks_up(body),
        deliveries=_choices(body), language="en" if lang == "en" else "am",
        browser_token=browsers.presented(cookies.read(request, "browser")),
    )  # fmt: skip
    return QuoteOut.model_validate(selectors.quote_out(db, quote, lang, guest=False))


@router.post("/checkout", response_model=OrderOut, tags=["checkout"])
def place_order(
    body: CheckoutIn,
    request: Request,
    response: Response,
    buyer: Buyer,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """Place the order. 201 the first time; 200 with the same order when the
    same idempotency key is sent again."""
    ratelimit.hit(f"checkout:{buyer.user.id}", 30, timedelta(hours=1))
    _cart(request, response, buyer, db, create=True)
    order, replayed = service.place_order(
        db,
        buyer.user,
        address_id=body.address_id,
        pick_up=_picks_up(body),
        deliveries=_choices(body),
        payment_method=body.payment_method,
        expected_total_santim=body.expected_total_santim,
        read=_read(body),
        language="en" if lang == "en" else "am",
        idempotency_key=body.idempotency_key,
        channel="telegram" if buyer.session.transport == "header" else "web",
        ip=client_ip(request),
        browser_token=_browser(request, response, db),
    )
    response.status_code = 200 if replayed else 201
    return OrderOut.model_validate(selectors.buyer_order(db, buyer.user.id, order.id, lang))


# -- guest checkout (C-07, D-108) ---------------------------------------------------


def _refuse_signed_in(principal: Principal | None) -> None:
    # A guest is a visitor. A signed-in person checks out from their account,
    # where their own limits apply; staff never shop with a staff session.
    _refuse_staff(principal)
    if principal is not None:
        raise Conflict(
            "guest_checkout_signed_in", "You are signed in: check out from your account instead."
        )


def _guest_fields(details: GuestDetailsIn) -> dict[str, Any]:
    """`service.guest_address`'s arguments, from the guest's form."""
    return {
        "recipient_name": details.recipient_name,
        "raw_phone": details.phone,
        "raw_phone2": details.phone2,
        "delivery_area_id": details.delivery_area_id,
        "landmark": details.landmark,
        "latitude": details.latitude,
        "longitude": details.longitude,
        "driver_notes": details.driver_notes,
        "place_name": details.place_name,
    }


@router.get("/checkout/guest/terms", response_model=GuestCheckoutTermsOut, tags=["checkout"])
def guest_checkout_terms(db: Db) -> GuestCheckoutTermsOut:
    """What ordering as a guest offers today (C-07, AD-13): whether it is on,
    the largest order a guest may pay at the door, and whether a guest may
    collect at the shop."""
    return GuestCheckoutTermsOut(
        enabled=settings_store.get_bool(db, "guest_checkout.enabled"),
        max_order_value_santim=settings_store.get_int(
            db, "risk.new_account_max_order_value_santim"
        ),
        shop_collection=settings_store.get_bool(db, "guest_checkout.shop_collection"),
    )


@router.post("/checkout/guest/quote", response_model=QuoteOut, tags=["checkout"])
def quote_guest_checkout(
    body: GuestQuoteIn,
    request: Request,
    response: Response,
    principal: OptionalPrincipal,
    db: Db,
    lang: LangQuery = "am",
) -> QuoteOut:
    """A guest's review step: every price, fee and total, computed by the
    server, for the delivery address the guest typed, and the notice the
    guest reads before placing the order (C-27), in `lang`."""
    _refuse_signed_in(principal)
    token = cookies.read(request, "cart")
    cart = service.cart_for_token(db, token) if token else None
    if cart is None:
        raise ValidationFailed("cart_empty", "Your cart is empty.")
    guest = service.guest_address(db, **_guest_fields(body.guest))
    quote = service.build_guest_quote(
        db, cart, guest, deliveries=_choices(body), language="en" if lang == "en" else "am",
        browser_token=_browser(request, response, db),
    )  # fmt: skip
    return QuoteOut.model_validate(selectors.quote_out(db, quote, lang, guest=True))


@router.post("/checkout/number", response_model=NumberLinkOut, tags=["checkout"])
def confirm_the_number(
    body: NumberLinkIn, request: Request, response: Response, principal: OptionalPrincipal, db: Db
) -> NumberLinkOut:
    """A link to the bot, where the person confirms the phone number of this order with Telegram's own
    button (D-208). Without a number: the own one, before anything is typed (D-215). No account is made,
    found or changed."""
    _refuse_staff(principal)
    made = number.start(
        db, browser_token=_browser(request, response, db), raw_phone=body.phone,
        ip=client_ip(request), again=body.again,
    )  # fmt: skip
    return NumberLinkOut(link=made.link, expires_at=made.expires_at)


@router.post("/checkout/number/standing", response_model=NumberStandingOut, tags=["checkout"])
def how_the_number_stands(body: NumberIn, request: Request, db: Db) -> NumberStandingOut:
    """For the page that waits: `waiting`, `confirmed`, `another_number` (Telegram has another one
    than the order), or `none`. Only the browser that asked learns it; of a number that was not typed
    here it learns the last four digits (D-215)."""
    token = browsers.presented(cookies.read(request, "browser"))
    state = number.standing(db, browser_token=token, raw_phone=body.phone)
    its = (
        number.confirmed_here(db, number.browser_ref(token), datetime.now(UTC))
        if state == "confirmed" and body.phone is None
        else None
    )
    return NumberStandingOut.model_validate(
        {"state": state, "ending": number.ending(its) if its else None}
    )


@router.get("/checkout/room", response_model=RoomOut, tags=["checkout"])
def what_may_be_ordered(
    request: Request, response: Response, principal: OptionalPrincipal, db: Db,
    offer_id: uuid.UUID | None = None,
    quantity: Annotated[int, Query(ge=1, le=MAX_QUANTITY_PER_LINE)] = 1,
    lang: LangQuery = "am",
) -> RoomOut:  # fmt: skip
    """Before anything is typed (D-215): what this person may order, and, where what stands on the page is
    more, why, and the way to confirm the own number in Telegram. With `offer_id`: so many of that one;
    without: what is in the cart."""
    _refuse_staff(principal)
    user = principal.user if principal is not None else None
    cart = _cart(request, response, principal, db, create=False)
    found = before.room_of(
        db, user, cart, offer_id=offer_id, quantity=quantity,
        browser_token=browsers.presented(cookies.read(request, "browser")),
        language="en" if lang == "en" else "am", now=datetime.now(UTC),
    )  # fmt: skip
    response.headers["Cache-Control"] = "no-store"
    return RoomOut.model_validate(found)


@router.post("/checkout/guest", response_model=GuestOrderOut, tags=["checkout"])
def place_guest_order(
    body: GuestCheckoutIn,
    request: Request,
    response: Response,
    principal: OptionalPrincipal,
    db: Db,
    lang: LangQuery = "am",
) -> GuestOrderOut:
    """Place a guest's order: 201 the first time; 200 with the same order
    when the same browser sends the same idempotency key again. The answer
    is the order's code and its secure tracking link: no
    account is made, found or signed in, whatever the phone number."""
    _refuse_signed_in(principal)
    token = cookies.read(request, "cart")
    if not token:
        raise ValidationFailed("cart_empty", "Your cart is empty.")
    order, replayed = service.place_guest_order(
        db,
        cart_token=token,
        guest_fields=_guest_fields(body.guest),
        ip=client_ip(request),
        browser_token=_browser(request, response, db),
        bot_token=body.bot_token,
        deliveries=_choices(body),
        payment_method=body.payment_method,
        expected_total_santim=body.expected_total_santim,
        read=_read(body),
        idempotency_key=body.idempotency_key,
        language=lang,
    )
    response.status_code = 200 if replayed else 201
    response.headers["Cache-Control"] = "no-store"
    link = service.issue_tracking_link(order)
    return GuestOrderOut(
        order_code=order.code, tracking_path=link.path, tracking_expires_at=link.expires_at
    )


@router.post("/checkout/guest/again", response_model=GuestOrderOut, tags=["checkout"])
def guest_order_again(
    body: GuestOrderAgainIn,
    request: Request,
    response: Response,
    principal: OptionalPrincipal,
    db: Db,
) -> GuestOrderOut:
    """The link of the order this browser placed as a guest a moment ago, for
    a page that was loaded again (D-128): with the key it was placed with, and
    for half an hour. Not while somebody is signed in, who may be somebody
    else. A POST, so that the key stands in no address and no log."""
    _refuse_signed_in(principal)
    order = service.guest_order_again(
        db, cart_token=cookies.read(request, "cart") or "",
        idempotency_key=body.idempotency_key,
    )  # fmt: skip
    response.headers["Cache-Control"] = "no-store"
    link = service.issue_tracking_link(order)
    return GuestOrderOut(
        order_code=order.code, tracking_path=link.path, tracking_expires_at=link.expires_at
    )


# -- the buyer's orders ------------------------------------------------------------


@router.get("/me/orders", response_model=list[OrderOut], tags=["orders"])
def list_my_orders(
    buyer: Buyer,
    db: Db,
    show: Literal["all", "to_receive"] = "all",
    before: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    lang: LangQuery = "am",
) -> list[OrderOut]:
    """Newest first; `to_receive`: only the orders with a part that has not
    ended."""
    rows = selectors.buyer_orders(
        db, buyer.user.id, lang, before=before, limit=limit, to_receive=show == "to_receive"
    )
    return [OrderOut.model_validate(row) for row in rows]


# Declared before `/me/orders/{order_id}` so "count" is not read as an id.
@router.get("/me/orders/count", response_model=OrderCountOut, tags=["orders"])
def count_my_orders(buyer: Buyer, db: Db) -> OrderCountOut:
    """How many orders the buyer still waits for."""
    return OrderCountOut(to_receive=selectors.orders_to_receive(db, buyer.user.id))


@router.get("/me/orders/{order_id}", response_model=OrderOut, tags=["orders"])
def read_my_order(order_id: uuid.UUID, buyer: Buyer, db: Db, lang: LangQuery = "am") -> OrderOut:
    return OrderOut.model_validate(selectors.buyer_order(db, buyer.user.id, order_id, lang))


# PROVISIONAL P-115-4: download links one buyer may ask for, per hour.
DOWNLOAD_LINKS_PER_HOUR = 60
PAYMENT_CLAIMS_PER_HOUR = 10  # PROVISIONAL P-132-3
ORDER_WORDS_PER_HOUR = 30  # answers and messages of one person (D-134)
PAYMENT_PROBLEMS_PER_DAY = 5  # PROVISIONAL P-132-3


@router.post(
    "/me/orders/{order_id}/items/{item_id}/download-link",
    response_model=DownloadLinkOut,
    tags=["orders"],
)
def make_download_link(
    order_id: uuid.UUID, item_id: uuid.UUID, buyer: Buyer, db: Db
) -> DownloadLinkOut:
    """A download link for a released digital file or link (D-115). It works
    for ten minutes, and only for this signed-in buyer."""
    ratelimit.hit(f"digital-download:{buyer.user.id}", DOWNLOAD_LINKS_PER_HOUR, timedelta(hours=1))
    return DownloadLinkOut.model_validate(
        digital.issue_download_link(db, buyer.user.id, order_id, item_id)
    )


def _attachment(file_name: str) -> str:
    """`Content-Disposition` for a download: a plain ASCII name for old
    browsers and the exact name, percent-encoded, for the rest (RFC 6266)."""
    ascii_name = "".join(
        ch if 32 <= ord(ch) < 127 and ch not in '"\\%' else "_" for ch in file_name
    )
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(file_name, safe='')}"


@router.get("/downloads/{item_id}", response_class=Response, tags=["orders"])
def download(
    item_id: uuid.UUID,
    buyer: Buyer,
    request: Request,
    db: Db,
    expires: Annotated[int, Query(ge=0)],
    signature: Annotated[str, Query(min_length=20, max_length=64)],
) -> Response:
    """The released item behind a download link (D-115): the file, as an
    attachment, or a redirect to the shop's own link. The link alone is not
    enough: the buyer it was made for must be signed in."""
    got = digital.open_download(
        db, buyer.actor(request), item_id, expires=expires, signature=signature
    )
    headers = {"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"}
    if got.redirect_to is not None:
        return Response(status_code=302, headers={**headers, "Location": got.redirect_to})
    assert got.data is not None
    assert got.content_type is not None
    assert got.file_name is not None
    return Response(
        content=got.data,
        media_type=got.content_type,
        headers={
            **headers,
            "Content-Disposition": _attachment(got.file_name),
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/me/orders/{order_id}/reorder", response_model=ReorderOut, tags=["orders"])
def reorder_my_order(
    order_id: uuid.UUID,
    buyer: Buyer,
    request: Request,
    response: Response,
    db: Db,
    lang: LangQuery = "am",
) -> ReorderOut:
    """Order again in one tap (C-19): the order's items go back in the cart
    at today's prices; the buyer then checks out as usual."""
    cart = _cart(request, response, buyer, db, create=True)
    assert cart is not None
    return ReorderOut.model_validate(service.reorder(db, cart, buyer.user.id, order_id, lang))


@router.post(
    "/me/orders/{order_id}/seller-orders/{seller_order_id}/cancel",
    response_model=OrderOut,
    tags=["orders"],
)
def cancel_my_seller_order(
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    body: CancelIn,
    buyer: Buyer,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    service.cancel_by_buyer(db, buyer.user, order_id, seller_order_id, reason=body.reason)
    return OrderOut.model_validate(selectors.buyer_order(db, buyer.user.id, order_id, lang))


@router.post(
    "/me/orders/{order_id}/seller-orders/{seller_order_id}/confirm-received",
    response_model=OrderOut,
    tags=["orders"],
)
def confirm_my_seller_order_received(
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    buyer: Buyer,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """ "The goods are right": the part completes now rather than when the
    problem window closes."""
    service.confirm_received(db, buyer.user, order_id, seller_order_id)
    return OrderOut.model_validate(selectors.buyer_order(db, buyer.user.id, order_id, lang))


@router.post(
    "/me/orders/{order_id}/seller-orders/{seller_order_id}/problem",
    response_model=OrderOut,
    tags=["orders"],
)
def report_a_problem(
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    body: ProblemIn,
    buyer: Buyer,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """ "Report a problem" inside the problem window (C-16). The shop answers it, and the part
    completes by no clock until it has ended (D-176)."""
    service.open_dispute(
        db, buyer.user, order_id, seller_order_id, problem_type=body.problem_type,
        description=body.description, wish=body.wish, wrong=body.goods, sizes=body.sizes,
    )  # fmt: skip
    return OrderOut.model_validate(selectors.buyer_order(db, buyer.user.id, order_id, lang))


@router.post(
    "/me/orders/{order_id}/seller-orders/{seller_order_id}/problem/messages",
    response_model=OrderOut,
    tags=["orders"],
)
def add_to_my_problem(
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    body: ProblemMessageIn,
    buyer: Buyer,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """The buyer adds to their open problem. The same `idempotency_key` sent
    again is the same message: it is there once, and told once (D-128)."""
    service.buyer_add_to_dispute(
        db, buyer.user, order_id, seller_order_id,
        body=body.body, idempotency_key=body.idempotency_key,
    )  # fmt: skip
    return OrderOut.model_validate(selectors.buyer_order(db, buyer.user.id, order_id, lang))


@router.post(
    "/me/orders/{order_id}/seller-orders/{seller_order_id}/paid",
    response_model=OrderOut,
    tags=["orders"],
)
def say_i_have_paid(
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    body: PaymentClaimIn,
    buyer: Buyer,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """ "I have paid" for a digital product the shop has accepted (D-132), or
    its correction. The shop is told; nothing is released by it."""
    service.refuse_digital_here()  # nothing digital is paid for inside Telegram or the app (D-204)
    ratelimit.hit(f"payment-claim:{buyer.user.id}", PAYMENT_CLAIMS_PER_HOUR, timedelta(hours=1))
    service.buyer_says_paid(
        db, buyer.user, order_id, seller_order_id, method=body.method, reference=body.reference
    )
    return OrderOut.model_validate(selectors.buyer_order(db, buyer.user.id, order_id, lang))


@router.post(
    "/me/orders/{order_id}/seller-orders/{seller_order_id}/payment-problem",
    response_model=OrderOut,
    tags=["orders"],
)
def report_a_payment_problem(
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    body: PaymentProblemIn,
    buyer: Buyer,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """The buyer paid for a digital product and does not get it: MarkX staff
    are asked to look (D-132)."""
    ratelimit.hit(f"payment-problem:{buyer.user.id}", PAYMENT_PROBLEMS_PER_DAY, timedelta(days=1))
    service.report_unreleased(
        db, buyer.user, order_id, seller_order_id, description=body.description
    )
    return OrderOut.model_validate(selectors.buyer_order(db, buyer.user.id, order_id, lang))


@router.post(
    "/me/orders/{order_id}/seller-orders/{seller_order_id}/received",
    response_model=OrderOut,
    tags=["orders"],
)
def say_whether_i_got_it(
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    body: ReceivedAnswerIn,
    buyer: Buyer,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """ "Did you get this order?" (D-134), where the shop marked it as failed or
    returned, or it ended by itself. "Yes" brings it to MarkX staff."""
    ratelimit.hit(f"order-words:{buyer.user.id}", ORDER_WORDS_PER_HOUR, timedelta(hours=1))
    order, part = aftercare.buyers_part(db, buyer.user, order_id, seller_order_id)
    aftercare.say_whether_received(db, order, part, got_it=body.got_it)
    return OrderOut.model_validate(selectors.buyer_order(db, buyer.user.id, order_id, lang))


@router.post(
    "/me/orders/{order_id}/seller-orders/{seller_order_id}/conversation",
    response_model=OrderOut,
    tags=["orders"],
)
def answer_staff_about_my_order(
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    body: ProblemMessageIn,
    buyer: Buyer,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """The buyer answers what MarkX staff asked about their order (D-134). The
    shop reads it too. The same `idempotency_key` is the same message."""
    ratelimit.hit(f"order-words:{buyer.user.id}", ORDER_WORDS_PER_HOUR, timedelta(hours=1))
    order, part = aftercare.buyers_part(db, buyer.user, order_id, seller_order_id)
    aftercare.buyer_writes(
        db, order, part, buyer.user.id, body=body.body, idempotency_key=body.idempotency_key
    )
    return OrderOut.model_validate(selectors.buyer_order(db, buyer.user.id, order_id, lang))


@router.get(
    "/me/orders/{order_id}/seller-orders/{seller_order_id}/alternatives",
    response_model=list[AlternativeOut],
    tags=["orders"],
)
def my_seller_order_alternatives(
    order_id: uuid.UUID, seller_order_id: uuid.UUID, buyer: Buyer, db: Db
) -> list[AlternativeOut]:
    """The next-best offer for each line of a part the seller declined or let
    expire (C-26)."""
    return [
        AlternativeOut.model_validate(row)
        for row in selectors.buyer_alternatives(db, buyer.user.id, order_id, seller_order_id)
    ]


@router.get("/track/{order_id}", response_model=OrderOut, tags=["orders"])
def track_order(
    order_id: uuid.UUID,
    expires: Annotated[int, Query(ge=0)],
    signature: Annotated[str, Query(min_length=20, max_length=64)],
    response: Response,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """The buyer's order page from a secure link, without signing in (D.14).
    It shows the handover code only on a guest's order, whose only page it
    is (C-07, D-108); never on a signed-in buyer's."""
    order = service.open_tracking_link(db, order_id, expires=expires, signature=signature)
    response.headers["Cache-Control"] = "no-store"
    page = OrderOut.model_validate(selectors.tracking_view(db, order, lang))
    # What was read may be newer than the look at the link, and then hold the new code (D-174).
    service.refuse_an_ended_link(db, order_id, signature)
    return page


def _guests_order(db: Session, order_id: uuid.UUID, expires: int, signature: str) -> Order:
    """A guest's order by its own link. A signed-in buyer's link keeps nothing: they have an
    account."""
    order = service.open_tracking_link(db, order_id, expires=expires, signature=signature)
    if order.buyer_user_id is not None:
        raise NotFound("order_not_found", "That order was not found.")
    return order


@router.get("/track/{order_id}/keep", response_model=KeepOut, tags=["orders"])
def where_a_guest_keeps_the_order(
    order_id: uuid.UUID,
    expires: Annotated[int, Query(ge=0)],
    signature: Annotated[str, Query(min_length=20, max_length=64)],
    response: Response,
    db: Db,
) -> KeepOut:
    """ "Keep your order" (D-167): in Telegram, or by email."""
    response.headers["Cache-Control"] = "no-store"
    order = _guests_order(db, order_id, expires, signature)
    return KeepOut(**asdict(kept.state(db, order, by_mail=service.mail_version(signature))))


@router.post("/track/{order_id}/keep/email", response_model=KeepOut, tags=["orders"])
def guest_keeps_the_order_by_email(
    order_id: uuid.UUID,
    body: KeepByEmailIn,
    expires: Annotated[int, Query(ge=0)],
    signature: Annotated[str, Query(min_length=20, max_length=64)],
    request: Request,
    db: Db,
) -> KeepOut:
    """The order's link, and what becomes of the order, go to this address. Another address
    corrects the first one, once; then every link that the first one got ends at once, and a code
    for the door that could be seen with it becomes a new one (`new_code`, D-174)."""
    order = _guests_order(db, order_id, expires, signature)
    by_mail = service.mail_version(signature)
    kept.keep_by_email(
        db, order, raw_email=body.email, language=body.language, ip=client_ip(request),
        by_mail=by_mail,
    )  # fmt: skip
    return KeepOut(**asdict(kept.state(db, order, by_mail=by_mail)))


@router.post("/track/{order_id}/keep/phone", response_model=KeepOut, tags=["orders"])
def guest_keeps_the_order_on_this_phone(
    order_id: uuid.UUID,
    body: PhoneYesIn,
    expires: Annotated[int, Query(ge=0)],
    signature: Annotated[str, Query(min_length=20, max_length=64)],
    request: Request,
    db: Db,
) -> KeepOut:
    """What becomes of the order is said on this phone from now on, where no Telegram says it
    (D-203)."""
    order = _guests_order(db, order_id, expires, signature)
    by_mail = service.mail_version(signature)
    kept.keep_on_phone(
        db, order, given=body.given(), language=body.language, ip=client_ip(request),
        by_mail=by_mail,
    )  # fmt: skip
    return _kept_here(db, order, signature, body.endpoint)


def _kept_here(db: Db, order: Order, signature: str, endpoint: str) -> KeepOut:
    said = kept.state(db, order, by_mail=service.mail_version(signature))
    return KeepOut(**asdict(said), on_this_phone=kept.on_this_phone(db, order, endpoint))


@router.post("/track/{order_id}/keep/phone/here", response_model=KeepOut, tags=["orders"])
def is_the_order_kept_on_this_phone(
    order_id: uuid.UUID,
    body: PhoneHereIn,
    expires: Annotated[int, Query(ge=0)],
    signature: Annotated[str, Query(min_length=20, max_length=64)],
    db: Db,
) -> KeepOut:
    """Whether its news come to the browser that asks: its own address is not written into a link."""
    order = _guests_order(db, order_id, expires, signature)
    return _kept_here(db, order, signature, body.endpoint)


@router.post("/track/{order_id}/keep/phone/no", response_model=KeepOut, tags=["orders"])
def guest_ends_the_news_on_this_phone(
    order_id: uuid.UUID,
    body: PhoneHereIn,
    expires: Annotated[int, Query(ge=0)],
    signature: Annotated[str, Query(min_length=20, max_length=64)],
    db: Db,
) -> KeepOut:
    order = _guests_order(db, order_id, expires, signature)
    kept.not_on_phone(db, order, endpoint=body.endpoint)
    return _kept_here(db, order, signature, body.endpoint)


@router.get("/guest-orders/lost", response_model=LostOrderWaysOut, tags=["orders"])
def how_a_guest_finds_an_order_again(db: Db) -> LostOrderWaysOut:
    return LostOrderWaysOut(telegram_link=kept.bot_link(), email=kept.email_offered(db))


@router.post("/guest-orders/lost", response_model=Ok, status_code=202, tags=["orders"])
def guest_lost_an_order(body: LostOrderIn, request: Request, db: Db) -> Ok:
    """The links of the open orders kept at this address go there once more (D-167). The answer is
    the same whether there is such an order or not."""
    kept.lost(
        db, raw_email=body.email, language=body.language, ip=client_ip(request),
        bot_token=body.bot_token,
    )  # fmt: skip
    return Ok()


@router.post("/guest-orders/emails", response_model=EndOrderEmailsOut, tags=["orders"])
def end_the_emails_of_an_order(
    body: EndOrderEmailsIn, request: Request, db: Db
) -> EndOrderEmailsOut:
    """One press in an email about an order without an account: nothing more of it goes to this
    address (D-167)."""
    emails, can_undo = kept.end_by_email(
        db, token=body.token, again=body.again, ip=client_ip(request)
    )
    return EndOrderEmailsOut(emails=emails, can_undo=can_undo)


@router.post(
    "/track/{order_id}/seller-orders/{seller_order_id}/cancel",
    response_model=OrderOut,
    tags=["orders"],
)
def guest_cancel_from_tracking_link(
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    expires: Annotated[int, Query(ge=0)],
    signature: Annotated[str, Query(min_length=20, max_length=64)],
    response: Response,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """A guest cancels one shop's part of their order from the secure link,
    before the shop answers (F-28, D-109). Only a guest's order: a signed-in
    buyer cancels from their own page. The answer is the link's page."""
    order = service.cancel_by_guest(
        db, order_id, seller_order_id, expires=expires, signature=signature
    )
    response.headers["Cache-Control"] = "no-store"
    return OrderOut.model_validate(selectors.tracking_view(db, order, lang))


@router.post(
    "/track/{order_id}/seller-orders/{seller_order_id}/received",
    response_model=OrderOut,
    tags=["orders"],
)
def guest_says_whether_they_got_it(
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    body: ReceivedAnswerIn,
    expires: Annotated[int, Query(ge=0)],
    signature: Annotated[str, Query(min_length=20, max_length=64)],
    response: Response,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """The same question, on a guest order's own link (D-134)."""
    order, part = aftercare.guests_part(
        db, order_id, seller_order_id, expires=expires, signature=signature
    )
    aftercare.say_whether_received(db, order, part, got_it=body.got_it)
    response.headers["Cache-Control"] = "no-store"
    return OrderOut.model_validate(selectors.tracking_view(db, order, lang))


@router.post(
    "/track/{order_id}/seller-orders/{seller_order_id}/conversation",
    response_model=OrderOut,
    tags=["orders"],
)
def guest_answers_staff(
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    body: ProblemMessageIn,
    expires: Annotated[int, Query(ge=0)],
    signature: Annotated[str, Query(min_length=20, max_length=64)],
    response: Response,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """A guest answers MarkX staff on the order's own link (D-134)."""
    order, part = aftercare.guests_part(
        db, order_id, seller_order_id, expires=expires, signature=signature
    )
    aftercare.buyer_writes(
        db, order, part, None, body=body.body, idempotency_key=body.idempotency_key
    )
    response.headers["Cache-Control"] = "no-store"
    return OrderOut.model_validate(selectors.tracking_view(db, order, lang))


# -- the seller's orders -----------------------------------------------------------


def _may_see_contact(context: SellerContext) -> bool:
    return seller_can(context.member.role, SellerCapability.SEE_BUYER_CONTACT)


def _seller_order_out(
    db: Db, context: SellerContext, seller_order_id: uuid.UUID, lang: str
) -> SellerOrderOut:
    return SellerOrderOut.model_validate(
        selectors.seller_order(
            db, context.seller.id, seller_order_id, lang, may_see_contact=_may_see_contact(context)
        )
    )


@seller_router.get("/orders", response_model=list[SellerOrderOut])
def list_seller_orders(
    context: OrderHandler,
    db: Db,
    status: Literal[
        "placed", "confirmed", "paid", "ready", "out_for_delivery", "delivered", "completed",
        "declined", "expired", "cancelled", "delivery_failed", "returned", "disputed", "refunded",
    ] | None = None,
    before: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    lang: LangQuery = "am",
) -> list[SellerOrderOut]:  # fmt: skip
    rows = selectors.seller_orders(
        db, context.seller.id, lang, status=status, before=before, limit=limit,
        may_see_contact=_may_see_contact(context),
    )  # fmt: skip
    return [SellerOrderOut.model_validate(row) for row in rows]


@seller_router.get("/customers", response_model=list[SellerCustomerOut])
def list_seller_customers(
    context: ContactViewer,
    db: Db,
    q: Annotated[str | None, Query(max_length=60)] = None,
    limit: Annotated[int, more()] = 200,
    lang: LangQuery = "am",
) -> list[SellerCustomerOut]:
    """The people this shop has served (S-11), newest first: only what its
    own order pages already show it. `q` finds a name or a phone number."""
    rows = selectors.seller_customers(db, context.seller.id, lang, query=q, limit=limit)
    return [SellerCustomerOut.model_validate(row) for row in rows]


@seller_router.get("/orders/{seller_order_id}", response_model=SellerOrderOut)
def read_seller_order(
    seller_order_id: uuid.UUID, context: OrderHandler, db: Db, lang: LangQuery = "am"
) -> SellerOrderOut:
    return _seller_order_out(db, context, seller_order_id, lang)


@seller_router.post("/orders/{seller_order_id}/confirm", response_model=SellerOrderOut)
def confirm_seller_order(
    seller_order_id: uuid.UUID,
    context: OrderHandler,
    db: Db,
    body: ConfirmIn | None = None,
    lang: LangQuery = "am",
) -> SellerOrderOut:
    """ "I have it, at this price": the order is confirmed (S-07). A part
    with an item made to order also says the day it will be ready (D-114)."""
    service.seller_respond(
        db, context.seller, context.member, seller_order_id, accept=True,
        ready_by=body.ready_by if body is not None else None,
    )  # fmt: skip
    return _seller_order_out(db, context, seller_order_id, lang)


@seller_router.post("/orders/{seller_order_id}/decline", response_model=SellerOrderOut)
def decline_seller_order(
    seller_order_id: uuid.UUID,
    body: DeclineIn,
    context: OrderHandler,
    db: Db,
    lang: LangQuery = "am",
) -> SellerOrderOut:
    service.seller_respond(
        db, context.seller, context.member, seller_order_id, accept=False, reason=body.reason
    )
    return _seller_order_out(db, context, seller_order_id, lang)


@seller_router.post("/orders/{seller_order_id}/ready", response_model=SellerOrderOut)
def mark_seller_order_ready(
    seller_order_id: uuid.UUID, context: OrderHandler, db: Db, lang: LangQuery = "am"
) -> SellerOrderOut:
    """Packed and waiting for the rider or the buyer (G.6)."""
    service.mark_ready(db, context.seller, context.member, seller_order_id)
    return _seller_order_out(db, context, seller_order_id, lang)


@seller_router.post("/orders/{seller_order_id}/dispatch", response_model=SellerOrderOut)
def dispatch_seller_order(
    seller_order_id: uuid.UUID,
    body: DispatchIn,
    context: OrderHandler,
    db: Db,
    lang: LangQuery = "am",
) -> SellerOrderOut:
    """With the rider (S-12); or, to another town and by bus, with whom, a number to call and the
    day on which it should arrive (D-180). Also the retry after a failed handover."""
    service.seller_dispatch(
        db, context.seller, context.member, seller_order_id,
        goes=_goes(body),
    )  # fmt: skip
    return _seller_order_out(db, context, seller_order_id, lang)


@seller_router.post("/orders/{seller_order_id}/handover", response_model=SellerOrderOut)
def hand_over_seller_order(
    seller_order_id: uuid.UUID,
    body: HandoverIn,
    context: OrderHandler,
    db: Db,
    lang: LangQuery = "am",
) -> SellerOrderOut:
    """Enter the buyer's handover code (C-15). Wrong attempts are limited."""
    service.seller_confirm_delivery(
        db, context.seller, context.member, seller_order_id, code=body.code
    )
    return _seller_order_out(db, context, seller_order_id, lang)


@seller_router.post("/orders/{seller_order_id}/delivery-failed", response_model=SellerOrderOut)
def report_seller_order_delivery_failed(
    seller_order_id: uuid.UUID,
    body: ReasonIn,
    context: OrderHandler,
    db: Db,
    lang: LangQuery = "am",
) -> SellerOrderOut:
    service.report_delivery_failed(
        db, context.seller, context.member, seller_order_id, reason=body.reason
    )
    return _seller_order_out(db, context, seller_order_id, lang)


@seller_router.post("/orders/{seller_order_id}/return", response_model=SellerOrderOut)
def return_seller_order(
    seller_order_id: uuid.UUID,
    body: ReasonIn,
    context: OrderHandler,
    db: Db,
    lang: LangQuery = "am",
) -> SellerOrderOut:
    """The goods are back on the shelf; the stock returns."""
    service.return_to_seller(
        db, context.seller, context.member, seller_order_id, reason=body.reason
    )
    return _seller_order_out(db, context, seller_order_id, lang)


@seller_router.post("/orders/{seller_order_id}/payment", response_model=SellerOrderOut)
def record_seller_order_payment(
    seller_order_id: uuid.UUID,
    body: PaymentRecordIn,
    context: OrderHandler,
    request: Request,
    db: Db,
    lang: LangQuery = "am",
) -> SellerOrderOut:
    """The buyer paid the seller directly (D.12): the seller's word, recorded.
    For a digital order (D-115), recording the payment releases the file,
    link or key (typed here, `digital_keys`) to the buyer at once."""
    service.record_direct_payment(
        db, context.seller, context.member, context.principal.actor(request), seller_order_id,
        method=body.method, digital_keys=body.digital_keys,
    )  # fmt: skip
    return _seller_order_out(db, context, seller_order_id, lang)


@seller_router.post("/orders/{seller_order_id}/payment-not-received", response_model=SellerOrderOut)
def say_not_received(
    seller_order_id: uuid.UUID,
    body: NotReceivedIn,
    context: OrderHandler,
    request: Request,
    db: Db,
    lang: LangQuery = "am",
) -> SellerOrderOut:
    """The shop's answer to "I have paid" when the money is not there (D-132)."""
    service.seller_says_not_received(
        db, context.seller, context.member, context.principal.actor(request), seller_order_id,
        claim_id=body.claim_id,
    )  # fmt: skip
    return _seller_order_out(db, context, seller_order_id, lang)


@seller_router.post("/orders/{seller_order_id}/end-unpaid", response_model=SellerOrderOut)
def end_unpaid(
    seller_order_id: uuid.UUID, context: OrderHandler, db: Db, lang: LangQuery = "am"
) -> SellerOrderOut:
    """The buyer said they had paid, the shop found nothing, and nothing came
    after that for a week: the shop ends the order (D-132)."""
    service.seller_ends_unpaid(db, context.seller, context.member, seller_order_id)
    return _seller_order_out(db, context, seller_order_id, lang)


@seller_router.post("/orders/{seller_order_id}/problem/reply", response_model=SellerOrderOut)
def reply_to_seller_order_problem(
    seller_order_id: uuid.UUID,
    body: ProblemMessageIn,
    context: OrderHandler,
    db: Db,
    lang: LangQuery = "am",
) -> SellerOrderOut:
    """The seller's answer to a problem the buyer reported (S-16). The same
    `idempotency_key` sent again is the same answer (D-128)."""
    service.seller_reply_to_dispute(
        db, context.seller, context.member, seller_order_id,
        body=body.body, idempotency_key=body.idempotency_key,
    )  # fmt: skip
    return _seller_order_out(db, context, seller_order_id, lang)


@seller_router.post("/orders/{seller_order_id}/conversation", response_model=SellerOrderOut)
def answer_staff_about_an_order(
    seller_order_id: uuid.UUID,
    body: ProblemMessageIn,
    context: OrderHandler,
    db: Db,
    lang: LangQuery = "am",
) -> SellerOrderOut:
    """The shop answers MarkX staff about an order (D-134). The buyer reads it too."""
    ratelimit.hit(
        f"order-words:{context.principal.user.id}", ORDER_WORDS_PER_HOUR, timedelta(hours=1)
    )
    aftercare.seller_writes(
        db, context.seller, context.member, seller_order_id,
        body=body.body, idempotency_key=body.idempotency_key,
    )  # fmt: skip
    return _seller_order_out(db, context, seller_order_id, lang)


# -- the staff orders desk -----------------------------------------------------------


@admin_router.get("", response_model=DeskOrdersOut)
def staff_orders(
    staff: OrderFinder,
    db: Db,
    show: Literal["needs", "on_the_way", "all", "dear_delivery"] = "needs",
    before: Annotated[
        uuid.UUID | None, Query(description="The last `seller_order_id` of the page before.")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> DeskOrdersOut:
    """The orders desk begins with this list (D-165): what needs somebody, the most urgent
    first and all of it; what is on its way; or every order, the newest first. A line for each
    shop's part, and nothing about the buyer."""
    return DeskOrdersOut.model_validate(desk.orders(db, show=show, before=before, limit=limit))


@admin_router.get("/problems", response_model=list[OpenProblemOut])
def staff_open_problems(
    staff: CaseHandler,
    db: Db,
    limit: Annotated[int, more()] = 50,
    between_them: Annotated[
        bool, Query(description="Those that shop and buyer are settling (D-176).")
    ] = False,
    seller_id: Annotated[
        uuid.UUID | None,
        Query(description="All problems of one shop, ended ones too, the newest first (D-189)."),
    ] = None,
) -> list[OpenProblemOut]:
    """Reported problems waiting for a decision, the most urgent first (AD-09)."""
    rows = (
        selectors.staff_open_problems(db, limit=limit, between_them=between_them)
        if seller_id is None
        else selectors.staff_problems_of_shop(db, seller_id, limit=limit)
    )
    return [OpenProblemOut.model_validate(row) for row in rows]


@admin_router.get("/without-sale", response_model=WithoutSaleListOut)
def orders_without_a_sale(staff: CaseHandler, db: Db) -> WithoutSaleListOut:
    """For each shop, how many of the orders it accepted in the last 30 days
    ended without a sale, beside the same for all shops together (D-134)."""
    return WithoutSaleListOut.model_validate(selectors.shops_without_sale(db, datetime.now(UTC)))


@admin_router.post("/seller-orders/{seller_order_id}/conversation", response_model=OrderOut)
def staff_write_to_both_sides(
    seller_order_id: uuid.UUID,
    body: ProblemMessageIn,
    staff: CaseHandler,
    request: Request,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """Staff ask the buyer and the shop about an order that waits for them
    (D-134). Both are told, read all of it and can answer there."""
    part = aftercare.staff_write(
        db, staff.actor(request), seller_order_id,
        body=body.body, idempotency_key=body.idempotency_key,
    )  # fmt: skip
    return OrderOut.model_validate(selectors.staff_order_by_id(db, part.order_id, lang))


@admin_router.post("/seller-orders/{seller_order_id}/decide-received", response_model=OrderOut)
def staff_decide_received(
    seller_order_id: uuid.UUID,
    body: DecideReceivedIn,
    staff: CaseHandler,
    request: Request,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """The buyer says they got an order that the shop calls failed: staff decide
    (D-134). "Delivered" charges MarkX's fee as for every completed sale."""
    part = aftercare.decide_received(
        db, staff.actor(request), seller_order_id, delivered=body.delivered, reason=body.reason
    )
    return OrderOut.model_validate(selectors.staff_order_by_id(db, part.order_id, lang))


@admin_router.get("/{code}", response_model=OrderOut)
def staff_read_order(
    # As somebody says it, also without the two letters before it (D-206).
    code: Annotated[str, Path(pattern=ORDER_CODE_SAID)],
    staff: OrderFinder,
    request: Request,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """Any order by its code, with every part and its full timeline (P11). It is
    written down who opened it, once an hour (D-133). A role that decides about
    bills and not about orders does not see how to reach the buyer
    (PROVISIONAL P-133-5)."""
    order = selectors.staff_order(db, code, lang)
    record_view(db, staff.actor(request), "order", order["id"])
    if not staff_can(staff.staff.role if staff.staff else "", StaffCapability.HANDLE_CASES):
        order["address"] = {
            key: None if key in selectors.HOW_TO_REACH_THE_BUYER else value
            for key, value in order["address"].items()
        }
        for part in order["seller_orders"]:
            part["by_phone"] = None  # whom staff reached, and the number (D-183)
    return OrderOut.model_validate(order)


@admin_router.post("/seller-orders/{seller_order_id}/dispatch", response_model=OrderOut)
def staff_dispatch_seller_order(
    seller_order_id: uuid.UUID,
    body: DispatchIn,
    staff: OrderIntervener,
    request: Request,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    seller_order = service.staff_dispatch(
        db, staff.actor(request), seller_order_id,
        goes=_goes(body),
    )  # fmt: skip
    return OrderOut.model_validate(selectors.staff_order_by_id(db, seller_order.order_id, lang))


@admin_router.post("/seller-orders/{seller_order_id}/look-at-report", response_model=OrderOut)
def staff_have_looked_at_a_report(
    seller_order_id: uuid.UUID,
    staff: CaseHandler,
    request: Request,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """Staff have looked at the buyer's report about a digital order that was said
    to be paid (D-135)."""
    part = aftercare.look_at_report(db, staff.actor(request), seller_order_id)
    return OrderOut.model_validate(selectors.staff_order_by_id(db, part.order_id, lang))


@admin_router.post("/seller-orders/{seller_order_id}/end-reported", response_model=OrderOut)
def staff_end_a_reported_order(
    seller_order_id: uuid.UUID,
    body: ReasonIn,
    staff: CaseHandler,
    request: Request,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """Staff end such an order, with a written reason that both sides read and can
    answer (D-135). No payment is recorded and the item is not released."""
    part = aftercare.end_reported(db, staff.actor(request), seller_order_id, reason=body.reason)
    return OrderOut.model_validate(selectors.staff_order_by_id(db, part.order_id, lang))


@admin_router.post("/seller-orders/{seller_order_id}/reissue-code", response_model=OrderOut)
def staff_reissue_handover_code(
    seller_order_id: uuid.UUID,
    body: ReasonIn,
    staff: OrderIntervener,
    request: Request,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """A new handover code for the buyer, after a lockout or a leak."""
    seller_order = service.staff_reissue_handover_code(
        db, staff.actor(request), seller_order_id, reason=body.reason
    )
    return OrderOut.model_validate(selectors.staff_order_by_id(db, seller_order.order_id, lang))


@admin_router.post("/seller-orders/{seller_order_id}/resolve-problem", response_model=OrderOut)
def staff_resolve_problem(
    seller_order_id: uuid.UUID,
    body: ResolveProblemIn,
    staff: CaseHandler,
    request: Request,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """Decide a reported problem, with a written reason (D.17). Release 1
    records the outcome; MarkX moves no money."""
    seller_order = service.resolve_dispute(
        db, staff.actor(request), seller_order_id,
        decision=CaseDecision(body.decision), reason=body.reason,
        goods_returned=body.goods_returned, amount_santim=body.amount_santim,
        happened=body.happened, sizes=body.sizes,
    )  # fmt: skip
    return OrderOut.model_validate(selectors.staff_order_by_id(db, seller_order.order_id, lang))
