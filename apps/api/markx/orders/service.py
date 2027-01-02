"""Cart, checkout and seller orders (blueprint D.10, D.11, G.5 to G.7, P9, P10).

`place_order`, `seller_respond`, `cancel_by_buyer` and
`expire_unanswered_orders` are the blueprint's critical operations (G.7). Each
runs in the caller's one transaction and is the only way to do what it does.

Nothing the browser sends is trusted. The browser says which offers, how many,
which address and which delivery method; every price, fee and total is read
again from the database here.

Locking. One operation may need several rows. They are always taken in this
order, and within a kind in ascending id order, so no two operations can each
hold what the other waits for:

    cart  ->  sellers  ->  offers  ->  seller orders  ->  stock (by offer id)

A guest's checkout, and that of an account with no confirmed phone number
(D-119), takes advisory locks on its phone number and network address right
after the cart, before any seller.

Rows that other rows point at (sellers, offers, seller orders) are locked with
FOR NO KEY UPDATE, never plain FOR UPDATE (D-027). Stock moves only through
`markx.offers.service`.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from types import EllipsisType
from typing import Any

from sqlalchemy import ColumnElement, and_, delete, exists, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, aliased

from markx.accounts import service as accounts
from markx.accounts.models import Address, User, UserStatus
from markx.accounts.permissions import SELLER_PERMISSIONS, SellerCapability, seller_can
from markx.audit import service as audit
from markx.audit.service import Actor
from markx.billing import founding
from markx.catalog import selectors as catalog_selectors
from markx.catalog import units, visibility
from markx.catalog.models import Product, ProductVariant
from markx.core import ratelimit, settings_store, shell
from markx.core.botcheck import GUEST_CHECKOUT_ACTION, get_bot_check
from markx.core.brand import BRAND
from markx.core.codes import new_order_code
from markx.core.errors import Conflict, NotFound, PermissionDenied, RateLimited, ValidationFailed
from markx.core.ethiopic import other_language
from markx.core.ids import uuid7
from markx.core.money import Money
from markx.core.phone import InvalidPhoneNumber, normalize_phone
from markx.core.security import (
    constant_time_equal,
    derive_numeric_code,
    encrypt_text,
    hash_token,
    keyed_hash,
    new_token,
    sign,
)
from markx.delivery import places, rider_links, ways
from markx.delivery.models import (
    COURIER_PHONE,
    MAX_HANDOVER_ATTEMPTS,
    MOST_DAYS,
    DeliveryArea,
    DeliveryMode,
    DeliveryZone,
    Region,
    Shipment,
    ShipmentStatus,
    Town,
    TrackingEvent,
)
from markx.delivery.ways import Place, Sends, Way, place_in
from markx.kept import service as kept
from markx.notifications import service as notifications
from markx.notifications import texts
from markx.offers import digital as digital_items
from markx.offers import family
from markx.offers import selectors as offer_selectors
from markx.offers import service as offers
from markx.offers.models import (
    DigitalDelivery,
    Inventory,
    InventoryReservation,
    Offer,
    OfferStatus,
    ReservationStatus,
)
from markx.ops import staff_events
from markx.ops.models import StaffEventKind
from markx.orders import crowd, last_days, limits, number, paying, received, stalled
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import (
    MAX_QUANTITY_PER_LINE,
    NOTE_MAX_CHARS,
    ActorType,
    Cart,
    CartItem,
    KeptChannel,
    KeptOrder,
    Order,
    OrderItem,
    OrderStatusEvent,
    PaymentMode,
    ReceivedCause,
    ReceivedQuestion,
    ReminderKind,
    SellerOrder,
    SellerOrderReminder,
    SellerOrderStatus,
)
from markx.orders.status import (
    AWAITING_HANDOVER,
    AWAITS_GOODS,
    CLOSED_WITH_REASON,
    PAYABLE,
    move_allowed,
)
from markx.payments import ledger
from markx.payments.fees import Fee, FeeLine, seller_order_fee
from markx.payments.models import (
    CommissionRule,
    FeeCharge,
    IntentStatus,
    PaymentAttempt,
    PaymentIntent,
    RuleScope,
)
from markx.saying_no import hidden, refusals
from markx.sellers import opening
from markx.sellers.hours import NOBODY_KNOWS
from markx.sellers.models import Seller, SellerMember, SellerStatus, Store
from markx.trust import conflict
from markx.trust.models import CaseDecision, CaseStatus, DisputeCase, DisputeItem, DisputeMessage

MAX_CART_LINES = 30
EXPIRY_BATCH = 200
# A digital item (D-115) is paid to the shop directly before it is released,
# so never in cash at a door (PROVISIONAL P-115-5).
DIGITAL_PAYMENT_METHODS = ("telebirr", "bank_transfer", "ethqr")

logger = logging.getLogger("markx.orders")
HANDOVER_CODE_PURPOSE = "handover"
# A tracking link outlives the longest order: fourteen days of hold, delivery,
# the problem window, and time to read the message (D-048).
TRACKING_LINK_SECONDS = 60 * 24 * 3600
_RULE_ORDER = (RuleScope.SELLER, RuleScope.PLAN, RuleScope.CATEGORY, RuleScope.DEFAULT)


def _now() -> datetime:
    return datetime.now(UTC)


# -- the cart --------------------------------------------------------------------


def user_cart(db: Session, user_id: uuid.UUID, *, create: bool, lock: bool = False) -> Cart | None:
    """The signed-in person's cart. With `lock`, the row is held until the
    transaction ends, which makes one buyer's checkouts run one at a time."""
    query = select(Cart).where(Cart.user_id == user_id)
    if lock:
        query = query.with_for_update()
    cart = db.scalar(query)
    if cart is None and create:
        # Two first requests at once: the unique constraint lets one insert win.
        db.execute(
            insert(Cart)
            .values(id=uuid7(), user_id=user_id)
            .on_conflict_do_nothing(index_elements=[Cart.user_id])
        )
        cart = db.scalar(query)
    return cart


def cart_for_token(db: Session, token: str) -> Cart | None:
    """An anonymous visitor's cart, found by the secret in their cookie. Only
    the token's hash is stored, as for sessions."""
    return db.scalar(select(Cart).where(Cart.anon_token_hash == hash_token(token)))


def create_anonymous_cart(db: Session) -> tuple[Cart, str]:
    token = new_token()
    cart = Cart(id=uuid7(), anon_token_hash=hash_token(token))
    db.add(cart)
    db.flush()
    return cart, token


def merge_anonymous_cart(db: Session, user_id: uuid.UUID, token: str) -> None:
    """A visitor filled a cart and then signed in: the lines move to their own
    cart, and the anonymous cart is gone. For a line in both, the larger
    quantity is kept. What they wrote for an item made to order comes along,
    and the newer words win (D-170)."""
    anonymous = cart_for_token(db, token)
    if anonymous is None:
        return
    own = user_cart(db, user_id, create=True, lock=True)
    assert own is not None
    existing = {
        item.offer_id: item
        for item in db.scalars(select(CartItem).where(CartItem.cart_id == own.id))
    }
    # Nothing of a shop that this account has hidden comes along (D-216).
    gone = hidden.of(db, hidden.Owner(user_id=user_id)).shops
    for item in db.scalars(
        select(CartItem)
        .join(Offer, Offer.id == CartItem.offer_id)
        .where(CartItem.cart_id == anonymous.id, *([Offer.seller_id.not_in(gone)] if gone else []))
        .order_by(CartItem.created_at)
    ):
        mine = existing.get(item.offer_id)
        if mine is not None:
            mine.quantity = max(mine.quantity, item.quantity)
            mine.price_seen_santim = item.price_seen_santim
            mine.unit_seen = item.unit_seen
            mine.note = item.note or mine.note
        elif len(existing) < MAX_CART_LINES:
            moved = CartItem(
                cart_id=own.id,
                offer_id=item.offer_id,
                quantity=item.quantity,
                price_seen_santim=item.price_seen_santim,
                unit_seen=item.unit_seen,
                note=item.note,
            )
            db.add(moved)
            existing[item.offer_id] = moved
    db.flush()
    db.execute(delete(Cart).where(Cart.id == anonymous.id))


def cart_item_count(db: Session, user_id: uuid.UUID | None, token: str | None) -> int:
    """How many items the caller's cart holds, for the page header (D-123):
    the quantities added up, and one for what is sold by the kilo and the like
    (`units.things`, D-215). It only reads. For someone who filled a cart as
    a visitor and then signed in, it is the number their cart will have once
    it is opened and the visitor's lines have moved into it, by the same
    rules (`merge_anonymous_cart`)."""

    def lines(
        owner: ColumnElement[bool], gone: Collection[uuid.UUID] = ()
    ) -> list[tuple[uuid.UUID, int]]:
        rows = db.execute(
            select(CartItem.offer_id, CartItem.quantity, CartItem.unit_seen)
            .join(Cart, Cart.id == CartItem.cart_id)
            .join(Offer, Offer.id == CartItem.offer_id)
            .where(owner, *([Offer.seller_id.not_in(gone)] if gone else []))
            .order_by(CartItem.created_at)
        ).all()
        return [(offer_id, units.things([(many, unit)])) for offer_id, many, unit in rows]

    held = dict(lines(Cart.user_id == user_id)) if user_id is not None else {}
    if token:
        visitors = Cart.anon_token_hash == hash_token(token)
        gone = hidden.of(db, hidden.Owner(user_id=user_id)).shops if user_id is not None else ()
        for offer_id, quantity in lines(visitors, gone):
            if offer_id in held:
                held[offer_id] = max(held[offer_id], quantity)
            elif len(held) < MAX_CART_LINES:
                held[offer_id] = quantity
    return sum(held.values())


def _min_level(db: Session) -> int:
    return settings_store.get_int(db, "sellers.min_level_to_publish")


def _check_quantity(quantity: int) -> None:
    if not 1 <= quantity <= MAX_QUANTITY_PER_LINE:
        raise ValidationFailed(
            "quantity_invalid", f"Choose a quantity from 1 to {MAX_QUANTITY_PER_LINE}."
        )


def _clean_note(note: str | None) -> str | None:
    """The buyer's words for an item made to order (D-114): trimmed, at most
    NOTE_MAX_CHARS characters, and None when there are none."""
    note = (note or "").strip()
    if len(note) > NOTE_MAX_CHARS:
        raise ValidationFailed(
            "buyer_note_too_long", f"Keep the note to {NOTE_MAX_CHARS} characters or fewer."
        )
    return note or None


def set_cart_item(
    db: Session,
    cart: Cart,
    offer_id: uuid.UUID,
    quantity: int,
    *,
    note: str | EllipsisType | None = ...,
    keep_larger: bool = False,
) -> None:
    """Put an offer in the cart, or change how many. The price recorded is the
    offer's price now: that is what the buyer is looking at.

    With `keep_larger`, a line already in the cart keeps the larger quantity,
    as when two carts meet: pressing "Add to cart" once more, or again after
    an answer that got lost, neither doubles nor lowers it.
    PROVISIONAL (P-123-6).

    More than there are, or than the shop gives in one order, lies in the cart, and the cart says so (D-215).

    `note` is the buyer's words for an item made to order (D-114): what they
    want made (size, colour, text). Left out (`...`), a line already in the
    cart keeps its note; None or blank removes it. A note goes only with an
    item made to order."""
    _check_quantity(quantity)
    cleaned = None if note is ... else _clean_note(note)
    row = db.execute(
        select(
            Offer.price_santim,
            Offer.made_to_order_days,
            Offer.digital_delivery,
            Product.unit,
        )
        .join(Seller, Seller.id == Offer.seller_id)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(
            Offer.id == offer_id,
            Offer.status == OfferStatus.ACTIVE,
            Seller.status == SellerStatus.ACTIVE,
            Seller.bill_paused_at.is_(None),  # D-116: new orders paused
            Seller.verification_level >= _min_level(db),
            ProductVariant.is_active,
            visibility.shown_to_buyers(),  # approved, with a ready photo (D-113)
            hidden.not_hidden(db, Seller.id),
        )
    ).first()
    if row is None:
        # An offer buyers cannot see looks exactly like one that does not exist.
        raise NotFound("offer_not_found", "That offer was not found.")
    price, made_to_order_days, digital_delivery, unit = row
    if digital_delivery is not None:
        refuse_digital_here()
    if cleaned is not None and made_to_order_days is None:
        raise ValidationFailed(
            "buyer_note_not_accepted", "A note can be added only to an item made to order."
        )
    if digital_delivery is not None and quantity != 1:
        # One copy: a file, a link or one key (D-115, PROVISIONAL P-115-3).
        raise ValidationFailed("digital_one_copy", "A digital item is bought one copy at a time.")
    others = db.scalars(
        select(Offer.digital_delivery.is_not(None))
        .join(CartItem, CartItem.offer_id == Offer.id)
        .where(CartItem.cart_id == cart.id, CartItem.offer_id != offer_id)
    ).all()
    if any(other != (digital_delivery is not None) for other in others):
        raise Conflict(
            "cart_mixes_digital",
            "Digital items are ordered on their own, apart from things that are delivered. "
            "Order the items in your cart first, or empty it.",
        )
    in_cart = set(db.scalars(select(CartItem.offer_id).where(CartItem.cart_id == cart.id)))
    if offer_id not in in_cart:
        _refuse_while_it_takes_no_orders(db, offer_id)
    if offer_id not in in_cart and len(in_cart) >= MAX_CART_LINES:
        raise Conflict("cart_full", f"A cart holds up to {MAX_CART_LINES} different items.")
    changes: dict[str, Any] = {
        "quantity": func.greatest(CartItem.quantity, quantity) if keep_larger else quantity,
        "price_seen_santim": price,
        "unit_seen": unit,
    }
    if note is not ...:
        changes["note"] = cleaned
    db.execute(
        insert(CartItem)
        .values(
            id=uuid7(),
            cart_id=cart.id,
            offer_id=offer_id,
            quantity=quantity,
            price_seen_santim=price,
            unit_seen=unit,
            note=cleaned,
        )
        .on_conflict_do_update(index_elements=[CartItem.cart_id, CartItem.offer_id], set_=changes)
    )
    _instead_of_what_is_gone(db, cart, offer_id)


def _instead_of_what_is_gone(db: Session, cart: Cart, offer_id: uuid.UUID) -> None:
    """The buyer has chosen a size (D-209): a line of the same product from before it had sizes, or
    with one that is not sold any more, asked for just that."""
    its = aliased(ProductVariant)
    same_product = (
        select(its.product_id).join(Offer, Offer.variant_id == its.id).where(Offer.id == offer_id)
    ).scalar_subquery()
    gone = (
        select(Offer.id)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(
            Product.id == same_product,
            Product.choices.is_not(None),
            Offer.status == OfferStatus.REMOVED,
        )
    )
    db.execute(delete(CartItem).where(CartItem.cart_id == cart.id, CartItem.offer_id.in_(gone)))


def _refuse_while_it_takes_no_orders(db: Session, offer_id: uuid.UUID) -> None:
    """The shop is away, or closed for longer than an order may wait (D-171): said before
    something of it comes into the cart. What is there stays, and the cart says it."""
    seller_id = db.scalar(select(Offer.seller_id).where(Offer.id == offer_id))
    assert seller_id is not None
    until = opening.hours_of(db, [seller_id])[seller_id].takes_orders_from(
        _now(), *opening.longest_wait(db)
    )
    if until is not None:
        raise Conflict(
            "shop_takes_no_orders",
            "This shop takes no orders at the moment. Its page says when it does again.",
            details={"orders_from": None if until == NOBODY_KNOWS else until.isoformat()},
        )


def remove_cart_item(db: Session, cart: Cart, offer_id: uuid.UUID) -> None:
    db.execute(delete(CartItem).where(CartItem.cart_id == cart.id, CartItem.offer_id == offer_id))


def clear_cart(db: Session, cart: Cart) -> None:
    db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))


def accept_cart_changes(db: Session, cart: Cart) -> int:
    """The buyer has seen the new prices and carries on (blueprint D.10:
    "opening the cart re-checks prices and stock and says what changed").
    Returns how many lines had a new price."""
    changed = 0
    rows = db.execute(
        select(CartItem, Offer.price_santim, Product.unit)
        .join(Offer, Offer.id == CartItem.offer_id)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(CartItem.cart_id == cart.id)
    ).all()
    for item, price, unit in rows:
        if item.price_seen_santim != price or item.unit_seen != unit:
            item.price_seen_santim, item.unit_seen = price, unit
            changed += 1
    db.flush()
    return changed


def reorder(
    db: Session, cart: Cart, buyer_id: uuid.UUID, order_id: uuid.UUID, language: str
) -> dict[str, Any]:
    """Order again in one tap (blueprint C-19): every item of one of the
    buyer's own orders goes back in the cart, from the same shop's same
    offer, through `set_cart_item` and so under every rule of the cart.

    The cart holds today's price, never the price paid: the reply gives both,
    and the cart re-checks prices and stock as always (D.10). An offer that is
    no longer on sale, or a full cart, leaves that item out and says why.
    PROVISIONAL (P-106-3): a line already in the cart keeps the larger of its
    quantity and the order's, so tapping twice never doubles anything."""
    order = db.scalar(select(Order).where(Order.id == order_id, Order.buyer_user_id == buyer_id))
    if order is None:
        # The same answer for another buyer's order and one that does not exist.
        raise NotFound("order_not_found", "That order was not found.")
    items = db.scalars(
        select(OrderItem)
        .join(SellerOrder, SellerOrder.id == OrderItem.seller_order_id)
        .where(SellerOrder.order_id == order.id)
        .order_by(SellerOrder.created_at, SellerOrder.id, OrderItem.id)
    ).all()
    wanted: dict[uuid.UUID, int] = {}
    lines: dict[uuid.UUID, OrderItem] = {}
    notes = dict(
        db.execute(
            select(CartItem.offer_id, CartItem.note).where(
                CartItem.cart_id == cart.id, CartItem.note.is_not(None)
            )
        ).all()
    )
    for item in items:
        wanted[item.offer_id] = min(
            MAX_QUANTITY_PER_LINE, wanted.get(item.offer_id, 0) + item.quantity
        )
        lines.setdefault(item.offer_id, item)
    in_cart: dict[uuid.UUID, int] = {}
    for row in db.execute(
        select(CartItem.offer_id, CartItem.quantity).where(CartItem.cart_id == cart.id)
    ):
        in_cart[row.offer_id] = row.quantity
    # So many the shop gives in one order now (D-215).
    most = {
        offer_id: limit
        for offer_id, limit in db.execute(
            select(Offer.id, Offer.most_per_order).where(
                Offer.id.in_(list(wanted)), Offer.most_per_order.is_not(None)
            )
        )
        if limit is not None
    }
    other = "en" if language == "am" else "am"
    added: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    for offer_id, quantity in wanted.items():
        item = lines[offer_id]
        title = getattr(item, f"title_{language}") or getattr(item, f"title_{other}")
        words = {
            "offer_id": offer_id,
            "title": title,
            "title_lang": other_language(title, language),
            "variant_label": getattr(item, f"variant_label_{language}")
            or getattr(item, f"variant_label_{other}"),
        }
        # Made to order (D-114): the same words as last time, unless the cart
        # already has the buyer's newer ones; a shop that now sells it from
        # stock takes no note.
        note = notes.get(offer_id) or item.buyer_note
        made_to_order = db.scalar(select(Offer.made_to_order_days).where(Offer.id == offer_id))
        try:
            set_cart_item(
                db, cart, offer_id,
                min(max(quantity, in_cart.get(offer_id, 0)), most.get(offer_id, MAX_QUANTITY_PER_LINE)),
                note=note if made_to_order is not None else None,
            )  # fmt: skip
        except (NotFound, Conflict) as refused:
            product = db.get(Product, item.product_id)
            product = catalog_selectors.resolve_merged(db, product) if product else None
            missing.append({
                **words,
                "product_slug": product.slug
                if product is not None and visibility.is_shown(db, product)
                else None,
                "reason": refused.code
                if refused.code in ("cart_full", "shop_takes_no_orders")
                else "choice_needed"
                if product is not None and visibility.is_shown(db, product)
                and family.on_sale(db, [product.id])
                else "offer_unavailable",
            })  # fmt: skip
            continue
        line = db.execute(
            select(CartItem.quantity, CartItem.price_seen_santim, CartItem.unit_seen).where(
                CartItem.cart_id == cart.id, CartItem.offer_id == offer_id
            )
        ).one()
        added.append({
            **words,
            "quantity": line.quantity,
            "unit": line.unit_seen,
            "unit_price_santim": line.price_seen_santim,
            "paid_unit_price_santim": item.unit_price_santim,
            "paid_unit": item.unit,
        })  # fmt: skip
    return {"order_id": order.id, "order_code": order.code, "added": added, "missing": missing}


# -- reading the cart against live data ----------------------------------------------


@dataclass(frozen=True, slots=True)
class Line:
    """One cart line beside everything it depends on, as the database has it now."""

    item: CartItem
    offer: Offer
    seller: Seller
    store: Store
    variant: ProductVariant
    product: Product
    available: int
    # Buyers may see the product: approved, with a ready photo (D-113).
    shown: bool
    # Its shop is not away, nor closed for longer than an order may wait (D-171).
    takes_orders: bool = True
    # The shop takes no orders from this buyer (D-216).
    refuses_buyer: bool = False
    # Where this size is not sold any more: another one is (D-209).
    sizes_left: bool = False

    @property
    def counts_as(self) -> uuid.UUID:
        """What is one product for the limits on waiting pieces: all its sizes together (D-209)."""
        return self.product.id if self.variant.choice is not None else self.offer.id

    @property
    def price(self) -> Money:
        return Money(self.offer.price_santim, self.offer.currency)

    @property
    def total(self) -> Money:
        return self.price * self.item.quantity

    @property
    def costs_otherwise(self) -> bool:
        """Since the buyer looked last the price is another one, or what it is for (D-215): 900 birr for a
        kilo are not 900 birr for a piece."""
        return (
            self.item.price_seen_santim != self.offer.price_santim
            or self.item.unit_seen != self.product.unit
        )


def load_lines(
    db: Session, cart_id: uuid.UUID, *, lock: bool = False, who: refusals.Buyer | None = None
) -> list[Line]:
    """The cart's lines in ascending offer id order.

    With `lock`, the sellers and then the offers are locked first, each in id
    order, so prices and statuses cannot change under an order being placed.
    `who`: the buyer, as far as MarkX knows who it is (D-216).
    """
    return _read_lines(
        db,
        list(
            db.scalars(
                select(CartItem).where(CartItem.cart_id == cart_id).order_by(CartItem.offer_id)
            )
        ),
        lock=lock, who=who,
    )  # fmt: skip


def line_of(db: Session, item: CartItem, who: refusals.Buyer | None = None) -> Line | None:
    """One line as it would stand in a cart, of something that is in none yet (D-215)."""
    found = _read_lines(db, [item], who=who) if db.get(Offer, item.offer_id) is not None else []
    return found[0] if found else None


def _read_lines(
    db: Session, items: Sequence[CartItem], *, lock: bool = False, who: refusals.Buyer | None = None
) -> list[Line]:
    if not items:
        return []
    offer_ids = [item.offer_id for item in items]
    if lock:
        seller_ids = set(db.scalars(select(Offer.seller_id).where(Offer.id.in_(offer_ids))))
        db.execute(
            select(Seller.id)
            .where(Seller.id.in_(seller_ids))
            .order_by(Seller.id)
            .with_for_update(key_share=True)
        )
        db.execute(
            select(Offer.id)
            .where(Offer.id.in_(offer_ids))
            .order_by(Offer.id)
            .with_for_update(key_share=True)
        )
    rows = db.execute(
        select(Offer, Seller, Store, ProductVariant, Product, Inventory)
        .join(Seller, Seller.id == Offer.seller_id)
        .join(Store, Store.seller_id == Seller.id)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .join(Inventory, Inventory.offer_id == Offer.id)
        .where(Offer.id.in_(offer_ids))
        .execution_options(populate_existing=True)
    ).all()
    by_offer = {offer.id: (offer, seller, store, variant, product, inv) for offer, seller, store, variant, product, inv in rows}  # fmt: skip
    shown = visibility.shown_ids(db, {product.id for *_, product, _inv in rows})
    now, wait = _now(), opening.longest_wait(db)
    takes_orders = {
        seller_id: hours.takes_orders_from(now, *wait) is None
        for seller_id, hours in opening.hours_of(db, {seller.id for _, seller, *_ in rows}).items()
    }
    left = family.on_sale(db, [product.id for *_, product, _inv in rows if product.choices])
    no = refusals.who_refuse(db, who, {seller.id for _, seller, *_ in rows}) if who else set()
    lines = []
    for item in items:
        offer, seller, store, variant, product, inventory = by_offer[item.offer_id]
        lines.append(
            Line(
                item=item, offer=offer, seller=seller, store=store, variant=variant,
                product=product, available=max(inventory.on_hand - inventory.reserved, 0),
                shown=product.id in shown, takes_orders=takes_orders[seller.id],
                sizes_left=product.id in left, refuses_buyer=seller.id in no,
            )
        )  # fmt: skip
    return lines


def line_problem(line: Line, min_level: int) -> str | None:
    """Why this line cannot be ordered right now, or None (G.5 step 2).
    A missing note on an item made to order is `missing_note`, not this."""
    if line.shown and line.product.choices and line.offer.status == OfferStatus.REMOVED:
        # From before it came in sizes, or a size that is not sold any more (D-209).
        return "choice_needed" if line.sizes_left else "offer_not_available"
    if line.offer.status != OfferStatus.ACTIVE:
        return "offer_not_available"
    if line.seller.status != SellerStatus.ACTIVE or line.seller.verification_level < min_level:
        return "seller_not_available"
    if line.seller.bill_paused_at is not None:
        # New orders paused while a monthly bill is overdue (D-116,
        # PROVISIONAL P-116-5).
        return "seller_not_available"
    if not line.shown or not line.variant.is_active:
        return "product_not_available"
    if line.refuses_buyer:
        return "shop_takes_none_from_you"
    if not line.takes_orders:
        return "shop_takes_no_orders"
    return None


def missing_note(line: Line) -> bool:
    """An item made to order needs the buyer's words: what to make (D-114)."""
    return line.offer.made_to_order_days is not None and not line.item.note


@dataclass(frozen=True, slots=True)
class DeliveryOption:
    method: DeliveryMode
    fee: Money
    promised_hours: int | None
    # To another town than the shop's (D-180).
    to_other_town: bool = False


# A digital item's one way to the buyer (D-115): released on MarkX, free.
DIGITAL_DELIVERY = DeliveryOption(DeliveryMode.DIGITAL, Money.zero(), None)


_IN_ORDER = tuple(DeliveryMode)


def delivery_options(
    lines: Sequence[Line], there: Sequence[Way], sends: Sends
) -> list[DeliveryOption]:
    """The ways one seller's lines can reach the buyer (blueprint J.9; `delivery.ways`).

    A way counts only if every line in the group goes it, because a
    seller order travels as one shipment. Collection at the shop is always free.
    """
    options = [
        DeliveryOption(way.method, Money(way.fee_santim), way.hours, not way.same_town)
        for way in sorted(there, key=lambda way: _IN_ORDER.index(way.method))
        if all(way.carries(line.offer) for line in lines)
    ]
    if all(sends.collected(line.offer) for line in lines):
        options.append(DeliveryOption(DeliveryMode.SHOP_COLLECTION, Money.zero(), None))
    return options


def stops_delivery(lines: Sequence[Line], there: Sequence[Way]) -> set[uuid.UUID]:
    """The offers that the shop does not bring there although it brings the rest: one parcel goes one
    way, so a single product that stays in the shop's town keeps all of them there (D-181). None
    where something is brought, or where nothing would be."""

    def goes(some: Sequence[Line]) -> bool:
        return any(all(way.carries(line.offer) for line in some) for way in there)

    stay = [line for line in lines if not goes([line])]
    rest = [line for line in lines if goes([line])]
    return {line.offer.id for line in stay} if stay and rest and goes(rest) else set()


def group_by_seller(lines: Iterable[Line]) -> list[list[Line]]:
    """Lines grouped by seller, the groups in ascending seller id order."""
    groups: dict[uuid.UUID, list[Line]] = {}
    for line in lines:
        groups.setdefault(line.seller.id, []).append(line)
    return [groups[seller_id] for seller_id in sorted(groups)]


# -- the quote -----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SellerQuote:
    seller: Seller
    store: Store
    lines: list[Line]
    delivery: DeliveryOption
    items_total: Money

    @property
    def total(self) -> Money:
        return self.items_total + self.delivery.fee


@dataclass(frozen=True, slots=True)
class GuestAddress:
    """Where a guest's order goes (C-07, D-108): the same details as a saved
    address, typed at checkout. They are kept only in the order's own copy of
    the address, never saved as an address, and the phone number is the
    guest's word: nobody confirmed it."""

    recipient_name: str
    phone: str
    phone2: str | None
    delivery_area_id: uuid.UUID
    landmark: str
    latitude: float | None
    longitude: float | None
    driver_notes: str | None
    # A town that is not on the list, as it was typed (D-180).
    place_name: str | None = None
    # A guest has no saved address and no gate photo (C-08 is for accounts).
    id: None = None
    gate_photo_id: None = None


@dataclass(frozen=True, slots=True)
class PicksUp:
    """Who picks everything up at the shops (D-187): in the place of an address, which nobody needs
    then. The number is the buyer's word, as in an address."""

    recipient_name: str
    phone: str


def picks_up(recipient_name: str, raw_phone: str) -> PicksUp:
    return PicksUp(" ".join(recipient_name.split()), accounts.parse_phone(raw_phone))


def guest_address(
    db: Session,
    *,
    recipient_name: str,
    raw_phone: str,
    raw_phone2: str | None,
    delivery_area_id: uuid.UUID | None,
    landmark: str | None,
    latitude: float | None,
    longitude: float | None,
    driver_notes: str | None,
    place_name: str | None = None,
) -> GuestAddress | PicksUp:
    """The guest's details, checked as a saved address is checked
    (`accounts.create_address`): an Ethiopian mobile number, an active area,
    a whole map pin or none. Without an area and a landmark the guest picks everything up (D-187)."""
    if delivery_area_id is None or landmark is None:
        return picks_up(recipient_name, raw_phone)
    area, typed = places.area_for(db, delivery_area_id, place_name)
    if (latitude is None) != (longitude is None):
        raise ValidationFailed("map_pin_incomplete", "A map pin needs both latitude and longitude.")
    return GuestAddress(
        recipient_name=" ".join(recipient_name.split()),
        phone=accounts.parse_phone(raw_phone),
        phone2=accounts.parse_phone(raw_phone2, field="phone2") if raw_phone2 else None,
        delivery_area_id=area.id,
        landmark=landmark.strip(),
        latitude=latitude,
        longitude=longitude,
        driver_notes=(driver_notes or "").strip() or None,
        place_name=typed,
    )


@dataclass(frozen=True, slots=True)
class Quote:
    # None for a digital order (D-115): it goes to no address. `PicksUp` (D-187): nothing is brought,
    # and there is no area and no place either.
    address: Address | GuestAddress | PicksUp | None
    area: DeliveryArea | None
    place: Place | None
    groups: list[SellerQuote]
    items_total: Money
    delivery_total: Money
    price_changes: list[dict[str, Any]] = field(default_factory=list)
    # Every line is a digital item (D-115): released on MarkX, never carried.
    is_digital: bool = False

    @property
    def grand_total(self) -> Money:
        return self.items_total + self.delivery_total

    @property
    def zone(self) -> DeliveryZone | None:
        return self.place.zone if self.place is not None else None

    @property
    def by_transport(self) -> list[SellerQuote]:
        """The parts that come by bus or another transport (D-180): nobody takes cash for them."""
        return [group for group in self.groups if group.delivery.method == DeliveryMode.TRANSPORT]

    @property
    def lines(self) -> list[Line]:
        return [line for group in self.groups for line in group.lines]


def build_quote(
    db: Session,
    user: User,
    cart: Cart,
    *,
    address_id: uuid.UUID | None,
    pick_up: PicksUp | None = None,
    deliveries: Mapping[str, str],
    lock: bool = False,
    language: limits.Language = "en",
    browser_token: str | None = None,
    now: datetime | None = None,
) -> Quote:
    """Price the cart for one address and one delivery choice per store.

    Everything is recomputed from the database: the cart contributes only
    which offers and how many. `deliveries` maps a store's link name to the
    chosen method. A cart of digital items (D-115) needs no address, and none is needed where
    everything is picked up at the shops (`pick_up`, D-187). `browser_token`: the number that was
    confirmed in this browser, and `language`: of what a shop that says no lets its buyer read (D-216).
    """
    now, here = now or _now(), number.browser_ref(browser_token)
    address = (
        accounts.get_own_address(db, user.id, address_id) if address_id is not None else pick_up
    )
    phone = None if address is None or cart_is_digital(db, cart.id) else address.phone
    quote = _quote(
        db, cart, address, deliveries=deliveries, lock=lock, language=language,
        who=refusals.buyer(db, user, here=here, now=now, phones=[phone]),
    )  # fmt: skip
    confirmed = user.phone is not None or (
        number.confirmed_here(db, here, now) is not None
        if phone is None
        else number.is_confirmed(db, here, phone, now)
    )
    _refuse_without_a_number(quote, confirmed=confirmed, language=language, phone=phone)
    return quote


def _refuse_without_a_number(
    quote: Quote, *, confirmed: bool, language: limits.Language, phone: str | None
) -> None:
    """A shop that takes such an order only with a confirmed phone number (D-216)."""
    if confirmed:
        return
    for group in quote.groups:
        if refusals.wants_a_number(group.seller, group.items_total.amount):
            least = group.seller.confirmed_number_from_santim or 0
            raise refusals.number_missing(group.store.name, least, language, phone)


def cart_is_digital(db: Session, cart_id: uuid.UUID) -> bool:
    """Whether the cart holds a digital item (D-115). A cart never mixes
    them with carried items (`set_cart_item`; the quote checks again)."""
    return (
        db.scalar(
            select(CartItem.id)
            .join(Offer, Offer.id == CartItem.offer_id)
            .where(CartItem.cart_id == cart_id, Offer.digital_delivery.is_not(None))
            .limit(1)
        )
        is not None
    )


def _refuse_digital_for_guest(db: Session, cart: Cart) -> None:
    """A digital item is downloaded by its signed-in buyer only (D-115): a
    guest, who has no account, cannot order one (and a guest pays at the
    door, C-07, which a digital item has none of)."""
    if cart_is_digital(db, cart.id):
        raise Conflict(
            "digital_needs_account",
            "A digital item can be downloaded only by its buyer, signed in. Sign in to order it.",
        )


def build_guest_quote(
    db: Session,
    cart: Cart,
    guest: GuestAddress | PicksUp,
    *,
    deliveries: Mapping[str, str],
    lock: bool = False,
    language: limits.Language = "en",
    browser_token: str | None = None,
    now: datetime | None = None,
) -> Quote:
    """The guest's review step (C-07, D-108): priced exactly as a signed-in
    buyer's, for the address the guest typed. Refused at once when guest
    checkout is off, when a shop's part would be collected rather than
    delivered to the door (unless operations allow it), and when the total
    is above a guest's largest pay-at-the-door order (AD-13), so the guest
    learns it before placing the order; placing checks everything again.
    `browser_token`: whether this browser has confirmed the number that was typed (D-215)."""
    _refuse_while_guest_checkout_is_off(db)
    _refuse_digital_for_guest(db, cart)
    now, here = now or _now(), number.browser_ref(browser_token)
    quote = _quote(
        db, cart, guest, deliveries=deliveries, lock=lock, language=language,
        who=refusals.buyer(db, None, here=here, now=now, phones=[guest.phone]),
    )  # fmt: skip
    if not settings_store.get_bool(db, "guest_checkout.shop_collection"):
        collected = sorted(
            group.store.slug
            for group in quote.groups
            if group.delivery.method == DeliveryMode.SHOP_COLLECTION
        )
        if collected:
            raise Conflict(
                "guest_collection_unavailable",
                "Guests pay at the door: choose delivery to your door, or sign in to collect at the "
                "shop.",
                details={"store_slugs": collected},
            )
    confirmed = number.is_confirmed(db, here, guest.phone, now)
    _refuse_without_a_number(quote, confirmed=confirmed, language=language, phone=guest.phone)
    _refuse_above_new_buyer_value(
        quote, limits.room(db, new=True, known=False, confirmed=confirmed),
        who=limits.Who(guest=True, confirmed=confirmed), language=language, phone=guest.phone,
    )  # fmt: skip
    return quote


def _quote(
    db: Session,
    cart: Cart,
    address: Address | GuestAddress | PicksUp | None,
    *,
    deliveries: Mapping[str, str],
    lock: bool,
    who: refusals.Buyer | None = None,
    language: limits.Language = "en",
) -> Quote:
    # A digital order (D-115) goes to no address: none is needed or used.
    is_digital = cart_is_digital(db, cart.id)
    if is_digital:
        refuse_digital_here()
    area: DeliveryArea | None = None
    place: Place | None = None
    if is_digital:
        address = None
    elif isinstance(address, PicksUp):
        # Nothing may be brought to somebody who has not said where (D-187).
        if any(way != DeliveryMode.SHOP_COLLECTION for way in deliveries.values()):
            raise ValidationFailed("address_required", "Choose where the order should go.")
    else:
        if address is None:
            raise ValidationFailed("address_required", "Choose where the order should go.")
        area = db.get(DeliveryArea, address.delivery_area_id)
        zone = db.get(DeliveryZone, area.zone_id) if area is not None else None
        if area is None or zone is None or not area.is_active or not zone.is_active:
            raise Conflict(
                "address_not_served", f"{BRAND} does not deliver to that address at the moment."
            )
        place = place_in(db, zone, db.get_one(Town, zone.town_id))

    lines = load_lines(db, cart.id, lock=lock, who=who)
    if not lines:
        raise ValidationFailed("cart_empty", "Your cart is empty.")
    if any((line.offer.digital_delivery is not None) != is_digital for line in lines):
        raise Conflict(
            "cart_mixes_digital",
            "Digital items are ordered on their own, apart from things that are delivered. "
            "Remove one kind from your cart first.",
        )
    # Said first, and by name: of somebody without an account the cart did not know it (D-216).
    if (no := next((line for line in lines if line.refuses_buyer), None)) is not None:
        rest = any(not line.refuses_buyer for line in lines)
        raise refusals.refused(no.store.name, language, rest=rest)
    min_level = _min_level(db)
    unavailable = [
        {"offer_id": str(line.offer.id), "reason": problem}
        for line in lines
        if (problem := line_problem(line, min_level)) is not None
    ]
    if unavailable:
        raise Conflict(
            "cart_item_unavailable",
            "Something in your cart can no longer be ordered.",
            details={"items": unavailable},
        )
    without_note = [str(line.offer.id) for line in lines if missing_note(line)]
    if without_note:
        raise ValidationFailed(
            "buyer_note_required",
            "Say what you want made for each item made to order.",
            details={"offer_ids": without_note},
        )
    _refuse_more_than_the_shop_gives(lines)

    # Read once the sellers are held: a shop that changes its price waits (`delivery.shops.say`).
    shops = {line.seller.id for line in lines}
    there = ways.of_shops(db, place, shops) if place is not None else {}
    sends = ways.sends(db, shops)
    groups: list[SellerQuote] = []
    for group in group_by_seller(lines):
        store = group[0].store
        chosen: str | None
        if is_digital:
            # Released on MarkX when the shop records the payment: free, and
            # the only way (D-115).
            options = {DeliveryMode.DIGITAL.value: DIGITAL_DELIVERY}
            chosen = deliveries.get(store.slug, DeliveryMode.DIGITAL.value)
        else:
            seller_id = group[0].seller.id
            options = {
                option.method.value: option
                for option in delivery_options(group, there.get(seller_id, []), sends[seller_id])
            }
            chosen = deliveries.get(store.slug)
        if chosen is None:
            raise ValidationFailed(
                "delivery_choice_missing",
                f"Choose how to receive the items from {store.name}.",
                details={"store_slug": store.slug, "methods": sorted(options)},
            )
        if chosen not in options:
            raise Conflict(
                "delivery_method_unavailable",
                f"{store.name} cannot send these items that way to your area.",
                details={"store_slug": store.slug, "methods": sorted(options)},
            )
        items_total = Money.zero()
        for line in group:
            items_total += line.total
        groups.append(SellerQuote(group[0].seller, store, group, options[chosen], items_total))
    unknown = sorted(set(deliveries) - {group.store.slug for group in groups})
    if unknown:
        raise ValidationFailed(
            "delivery_choice_unknown",
            "A delivery choice was sent for a store that is not in the cart.",
            details={"store_slugs": unknown},
        )

    items_total, delivery_total = Money.zero(), Money.zero()
    for quoted in groups:
        items_total += quoted.items_total
        delivery_total += quoted.delivery.fee
    price_changes = [
        {
            "offer_id": str(line.offer.id),
            "price_seen_santim": line.item.price_seen_santim,
            "price_santim": line.offer.price_santim,
        }
        for line in lines
        if line.costs_otherwise
    ]
    return Quote(
        address, area, place, groups, items_total, delivery_total, price_changes, is_digital
    )


# -- commission ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CommissionRate:
    """What is copied onto an order line at placement (D-042, D-099): the
    rate, the rule it came from and that rule's cap per order."""

    bps: int
    rule_id: uuid.UUID | None
    cap_santim: int | None


NO_COMMISSION = CommissionRate(bps=0, rule_id=None, cap_santim=None)


def commission_rate(
    db: Session, *, payment_kind: str, seller: Seller, category_id: uuid.UUID, at: datetime
) -> CommissionRate:
    """The fee rule in force for one order line (blueprint J.8): the most
    specific rule wins, seller, then plan, then category, then default.

    No rule means no fee. Direct orders carry none in year one (D.19), and
    that is true because no direct rule exists, not because it is assumed here.
    """
    in_force = list(
        db.scalars(
            select(CommissionRule)
            .where(
                CommissionRule.payment_kind == payment_kind,
                CommissionRule.valid_from <= at,
                (CommissionRule.valid_to.is_(None)) | (CommissionRule.valid_to > at),
            )
            .order_by(CommissionRule.valid_from.desc(), CommissionRule.id.desc())
        )
    )
    for scope in _RULE_ORDER:
        for rule in in_force:
            if rule.scope == scope and _rule_applies(rule, seller, category_id):
                return CommissionRate(
                    bps=rule.rate_bps, rule_id=rule.id, cap_santim=rule.cap_santim
                )
    return NO_COMMISSION


def fee_lines(
    items: Iterable[OrderItem], less: Mapping[uuid.UUID, int] | None = None
) -> list[FeeLine]:
    """An order's lines as the fee calculation reads them (`payments.fees`). `less`: what the shop
    gave back of a line's price (D-176)."""
    return [
        FeeLine(
            line_total_santim=item.line_total_santim - (less or {}).get(item.id, 0),
            commission_bps=item.commission_bps,
            commission_rule_id=item.commission_rule_id,
            commission_cap_santim=item.commission_cap_santim,
        )
        for item in items
    ]


def _rule_applies(rule: CommissionRule, seller: Seller, category_id: uuid.UUID) -> bool:
    if rule.scope == RuleScope.SELLER:
        return rule.seller_id == seller.id
    if rule.scope == RuleScope.PLAN:
        return rule.plan == seller.plan
    if rule.scope == RuleScope.CATEGORY:
        return rule.category_id == category_id
    return rule.scope == RuleScope.DEFAULT


# -- place_order (G.5) -----------------------------------------------------------------


def _new_code(db: Session) -> str:
    for _ in range(10):
        code = new_order_code()
        if db.scalar(select(Order.id).where(Order.code == code)) is None:
            return code
    raise RuntimeError("could not find a free order code")


def _digital_snapshot(buyer: User) -> dict[str, Any]:
    """A digital order's copy of "where it goes" (D-115): nowhere. The same
    keys as an address, empty, except the buyer's name and phone number,
    which the shop sees once it accepts (C.5), as for any order: the buyer
    pays the shop directly."""
    return {
        "address_id": None, "recipient_name": buyer.name or None, "phone": buyer.phone,
        "phone2": None, "area_name_am": None, "area_name_en": None, "zone_code": None,
        "zone_name_am": None, "zone_name_en": None, "city": None, "landmark": None,
        "latitude": None, "longitude": None, "driver_notes": None, "gate_photo_id": None,
        "digital": True,
    }  # fmt: skip


def _pick_up_snapshot(buyer: PicksUp) -> dict[str, Any]:
    """The same of an order whose every part is picked up at its shop (D-187): who comes for it, and
    nothing about a place. The keys are those of an address."""
    return {
        "address_id": None, "recipient_name": buyer.recipient_name, "phone": buyer.phone,
        "phone2": None, "area_name_am": None, "area_name_en": None, "zone_code": None,
        "zone_name_am": None, "zone_name_en": None, "city": None, "town_name_am": None,
        "town_name_en": None, "region_name_am": None, "region_name_en": None, "place_name": None,
        "town_has_areas": None, "landmark": None, "latitude": None, "longitude": None,
        "driver_notes": None, "gate_photo_id": None, "collected": True,
    }  # fmt: skip


def _zone_of_the_shop(db: Session, seller: Seller) -> uuid.UUID:
    """For an order without a place (D-187): it is "collected in a zone" (`carried_order_has_a_zone`),
    that of the shop's town; in Addis Ababa, whose shops say no area, the first one."""
    return db.scalars(
        select(DeliveryZone.id)
        .where(DeliveryZone.town_id == seller.town_id)
        .order_by(DeliveryZone.is_active.desc(), DeliveryZone.position, DeliveryZone.code)
        .limit(1)
    ).one()


def _snapshot(db: Session, quote: Quote, buyer_user_id: uuid.UUID | None) -> dict[str, Any]:
    if quote.is_digital:
        return _digital_snapshot(_buyer(db, buyer_user_id))
    if isinstance(quote.address, PicksUp):
        return _pick_up_snapshot(quote.address)
    return _address_snapshot(db, quote)


def _address_snapshot(db: Session, quote: Quote) -> dict[str, Any]:
    address, area, place = quote.address, quote.area, quote.place
    assert address is not None
    assert not isinstance(address, PicksUp)
    assert area is not None
    assert place is not None
    zone, town = place.zone, place.town
    region = db.get_one(Region, town.region_id)
    return {
        # A guest's address was typed, never saved (D-108): no id.
        "address_id": str(address.id) if address.id is not None else None,
        "recipient_name": address.recipient_name,
        "phone": address.phone,
        "phone2": address.phone2,
        # A town that is not on the list is called as it was typed (D-180).
        "area_name_am": address.place_name or area.name_am,
        "area_name_en": address.place_name or area.name_en,
        "zone_code": zone.code,
        "zone_name_am": address.place_name or zone.name_am,
        "zone_name_en": address.place_name or zone.name_en,
        "city": address.place_name or zone.city,
        # Since D-180: the town and its region, as they were called when it was ordered.
        "town_name_am": address.place_name or town.name_am,
        "town_name_en": address.place_name or town.name_en,
        "region_name_am": region.name_am,
        "region_name_en": region.name_en,
        "place_name": address.place_name,
        # Its areas have names of their own (Addis Ababa), or the area is the town.
        "town_has_areas": town.markx_prices,
        "landmark": address.landmark,
        "latitude": address.latitude,
        "longitude": address.longitude,
        "driver_notes": address.driver_notes,
        # The gate photo's id, never its file (C-08; D-107).
        "gate_photo_id": str(address.gate_photo_id) if address.gate_photo_id else None,
    }


@dataclass(frozen=True, slots=True)
class _ProductCopy:
    """What an order line copies from the catalogue, in both languages."""

    title_am: str
    title_en: str
    variant_labels: dict[uuid.UUID, tuple[str, str]]


def _product_copy(db: Session, product: Product) -> _ProductCopy:
    am = catalog_selectors.product_out(db, product, "am")
    en = catalog_selectors.product_out(db, product, "en")
    english = {variant["id"]: str(variant["label"]) for variant in en["variants"]}
    return _ProductCopy(
        # A product may have a name in one language only; fall back to it.
        title_am=str(am["name_am"] or am["name"]),
        title_en=str(en["name_en"] or en["name"]),
        variant_labels={
            variant["id"]: (str(variant["label"]), english.get(variant["id"], ""))
            for variant in am["variants"]
        },
    )


def _order_handlers(db: Session, seller_id: uuid.UUID) -> list[uuid.UUID]:
    """The members of a seller who are told about its orders (blueprint C.3)."""
    roles = [role.value for role in SELLER_PERMISSIONS[SellerCapability.HANDLE_ORDERS]]
    return list(
        db.scalars(
            select(SellerMember.user_id)
            .where(
                SellerMember.seller_id == seller_id,
                SellerMember.is_active,
                SellerMember.role.in_(roles),
            )
            .order_by(SellerMember.created_at)
        )
    )


def _notify_seller(
    db: Session, seller_order: SellerOrder, order: Order, template: str, **more: int | str
) -> None:
    for user_id in _order_handlers(db, seller_order.seller_id):
        notifications.notify(
            db, user_id, template,
            {
                "seller_id": str(seller_order.seller_id),
                "seller_order_id": str(seller_order.id),
                "order_code": order.code,
                **more,
            },
        )  # fmt: skip


def _notify_buyer(
    db: Session, seller_order: SellerOrder, order: Order, template: str, **more: int | str
) -> None:
    if order.buyer_user_id is None:
        # Never to the account that has the number (C-07, D-108): only where the
        # guest chose to keep this order (D-167).
        kept.tell_whoever_keeps(db, order, template, seller_order.id)
        return
    notifications.notify(
        db, order.buyer_user_id, template,
        {
            "order_id": str(order.id), "seller_order_id": str(seller_order.id),
            "order_code": order.code, **more,
        },
    )  # fmt: skip


def next_best_offers(db: Session, seller_order: SellerOrder, order: Order) -> list[dict[str, Any]]:
    """For each line of a seller order, the best offer in stock for the same
    variant from another seller (C-26), ranked as on the product page for the
    buyer's delivery zone. Lines with no other offer are left out. Whoever picks everything up has
    said no place (D-187): then it is the town of the shop, to which the buyer would have come."""
    zone_code = order.address_snapshot.get("zone_code")
    if zone_code is None and order.delivery_zone_id is not None:
        zone_code = db.get_one(DeliveryZone, order.delivery_zone_id).code
    buyer = db.get(User, order.buyer_user_id) if order.buyer_user_id is not None else None
    # Nor a shop that takes nothing from this buyer (D-216).
    no = refusals.all_who_refuse(
        db, refusals.buyer(db, buyer, here=None, now=_now(), phones=[order.guest_phone])
    )
    found = []
    for item in db.scalars(
        select(OrderItem).where(OrderItem.seller_order_id == seller_order.id).order_by(OrderItem.id)
    ):
        offer = offer_selectors.next_best_offer(
            db,
            item.variant_id,
            zone_code=zone_code,
            exclude_seller_id=seller_order.seller_id,
            refusing=no,
        )
        if offer is not None:
            found.append({"order_item_id": item.id, "quantity": item.quantity, "offer": offer})
    return found


def _say_that_it_came_to_nothing(
    db: Session, seller_order: SellerOrder, order: Order, template: str
) -> None:
    """The seller declined or stayed silent. One message to the buyer (D-200): when another shop has
    any of it (C-26) the same message says so, and the order's page shows those offers at the price
    they have when the buyer looks. A guest finds them there as well (D-108)."""
    elsewhere = 0
    if order.buyer_user_id is not None:
        # As the buyer sees it, and not as whoever declines: each has shops that they do not want to see.
        with hidden.looking_as(hidden.Owner(user_id=order.buyer_user_id)):
            elsewhere = len(next_best_offers(db, seller_order, order))
    _notify_buyer(
        db, seller_order, order, template, **({"elsewhere": elsewhere} if elsewhere else {})
    )


def open_orders_of(db: Session, whose: Any, *, now: datetime) -> int:
    """The same of anybody, for what a page says before anything is typed (`before`)."""
    return _open_orders(db, whose, now=now)


def open_order_count(db: Session, user_id: uuid.UUID, *, now: datetime | None = None) -> int:
    """How many of this buyer's orders still have a part that they wait for: one that was handed
    over takes no place any more (D-183, PROVISIONAL P-183-1).

    A part stalled on the road or after a failed handover past its limit does
    not count (M6, D-099): only the shop can move it on, and staff are told.
    It keeps its status and its stock (`orders.stalled`)."""
    return _open_orders(db, Order.buyer_user_id == user_id, now=now or _now())


def _takes_a_place(db: Session, now: datetime) -> tuple[Any, ...]:
    return SellerOrder.status.in_(sorted(AWAITS_GOODS)), ~stalled.stalled(db, now)


def _open_ones(
    db: Session, whose: Any, now: datetime, *, browser: bytes | None = None
) -> list[limits.OpenOrder]:
    """The orders that `_open_orders` counted, for the words of a refusal."""
    counts = _takes_a_place(db, now)
    counted = limits.open_ones(
        db, whose, counts=and_(*counts, ~paying.waiting_for_staff()), browser=browser
    )
    return counted or limits.open_ones(db, whose, counts=and_(*counts), browser=browser)


def _open_orders(db: Session, whose: Any, *, now: datetime) -> int:
    """`open_order_count` for any one buyer: an account, a guest's phone
    number or the network address guest orders came from (D-108)."""

    def count(*more: Any) -> int:
        query = (
            select(func.count(func.distinct(SellerOrder.order_id)))
            .join(Order, Order.id == SellerOrder.order_id)
            .where(whose, *_takes_a_place(db, now), *more)
        )
        return int(db.scalar(query) or 0)

    # One order that the buyer says is paid, and asked MarkX for help with, is
    # left out (D-132, PROVISIONAL P-132-4). Only one: or saying so again and
    # again would open more and more orders.
    everything = count()
    return max(count(~paying.waiting_for_staff()), everything - 1) if everything else 0


# -- limits against holding a rival's stock (H2, D-099) ----------------------------------
#
# A buyer, or several accounts together, could keep a shop's stock held by
# ordering again and again: every order holds its units at once, until the
# shop answers or its response window passes. Two limits, both PROVISIONAL
# (P-099-3 to P-099-6, `core/settings_store.py`), checked under the buyer's
# cart lock, so two checkouts of one buyer cannot both pass them:
#
# - the units one buyer's unanswered (`placed`) parts may hold, per offer and
#   per shop; an answered part no longer counts, so a buyer whose order the
#   shop confirmed may order more;
# - a cool-down: a buyer who cancelled too many orders within a period may
#   not place another until enough of those cancellations are older than it.
#   Only the buyer's own cancellations count, never a shop's decline or an
#   order the shop let expire. Each order counts once, however many of its
#   parts were cancelled.
#
# Several accounts working together are bounded by the same limits on each
# account, and each account needs its own verified phone number (D.2).
# Since D-119 an account may have none (email and password, Telegram not
# connected): such an account is held to the guest limits as well, counted
# per network address, as the section on guest checkout explains.


def _cancellation_cooldown_ends(db: Session, whose: Any, now: datetime) -> datetime | None:
    """When one buyer may order again, or None while no cool-down applies.

    `whose` selects the buyer's orders: an account's, or for a guest the
    orders of one phone number or of one network address (D-109: a guest may
    cancel since F-28, so the cool-down counts for guests as the other
    buying limits do, D-108). Only the buyer's own cancellations count."""
    allowed = settings_store.get_int(db, "orders.cancellations_before_cooldown")
    period = timedelta(hours=settings_store.get_int(db, "orders.cancellation_cooldown_hours"))
    cancelled_at = func.max(OrderStatusEvent.occurred_at)
    recent = list(
        db.scalars(
            select(cancelled_at)
            .join(SellerOrder, SellerOrder.id == OrderStatusEvent.seller_order_id)
            .join(Order, Order.id == SellerOrder.order_id)
            .where(
                whose,
                OrderStatusEvent.to_status == SellerOrderStatus.CANCELLED,
                OrderStatusEvent.actor_type == ActorType.BUYER,
                # Not what the shop had not sent in time (D-184).
                OrderStatusEvent.reason.is_distinct_from(CANCELLED_LATE),
                OrderStatusEvent.occurred_at > now - period,
            )
            .group_by(SellerOrder.order_id)
            .order_by(cancelled_at.desc())
        )
    )
    if len(recent) < allowed:
        return None
    # Ordering is allowed again once the cancellation that makes the count
    # reach the limit is older than the period.
    return recent[allowed - 1] + period


def _refuse_while_it_goes(db: Session, user_id: uuid.UUID) -> None:
    """No new order of an account that is about to be deleted (D-204). The cart is held: deleting takes
    it first too, so an order is there before and seen, or it is refused here."""
    # Imported here: deleting an account looks at its orders.
    from markx.leaving.service import open_one

    if open_one(db, user_id=user_id) is not None:
        raise Conflict(
            "account_going",
            "You asked us to delete this account. To order again, keep the account first.",
        )


def refuse_digital_here() -> None:
    """Before a digital item is put into the cart, ordered or paid for: not inside Telegram, and not in
    the app (D-204; `core.shell`)."""
    if not shell.sells_digital():
        raise Conflict("digital_not_here", "Files, keys and links cannot be bought here.")


def _refuse_during_cancellation_cooldown(db: Session, user: User, now: datetime) -> None:
    again_at = _cancellation_cooldown_ends(db, Order.buyer_user_id == user.id, now)
    if again_at is not None:
        raise Conflict(
            "cancellation_cooldown",
            "You cancelled several orders recently, so new orders are paused for a while. "
            "Please try again later.",
            details={"order_again_at": again_at.isoformat()},
        )


def _refuse_during_guest_cancellation_cooldown(db: Session, whose: Any, now: datetime) -> None:
    """The cool-down of a guest's number (D-109), and of the browser (D-208). Guest orders only for the
    number: an account's cancellations never count against a guest with its number, nor a guest's
    against the account."""
    again_at = _cancellation_cooldown_ends(db, whose, now)
    if again_at is not None:
        raise Conflict(
            "cancellation_cooldown",
            "You cancelled several orders recently, so new orders are paused for a while. "
            "Please try again later.",
            details={"order_again_at": again_at.isoformat()},
        )


# Since the founder's decision of 2 January 2027 (D-215) the first of the two holds only for people whose
# phone number nobody has confirmed: whoever has confirmed it orders as many as the shop has.


@dataclass(frozen=True, slots=True)
class TooMany:
    """More pieces than somebody may order whose number nobody has confirmed: of one product, or of one shop."""

    of_shop: bool
    limit: int
    offer_id: uuid.UUID
    store_slug: str


def waiting_pieces(db: Session, whose: Any) -> tuple[dict[uuid.UUID, int], dict[uuid.UUID, int]]:
    """How many pieces wait for a shop's answer in the orders of one buyer: of each product, all its sizes
    together, and of each shop."""
    waiting = db.execute(
        select(family.LINE, SellerOrder.seller_id, func.sum(OrderItem.quantity))
        .join(SellerOrder, SellerOrder.id == OrderItem.seller_order_id)
        .join(Offer, Offer.id == OrderItem.offer_id)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .join(Order, Order.id == SellerOrder.order_id)
        .where(whose, SellerOrder.status == SellerOrderStatus.PLACED)
        .group_by(family.LINE, SellerOrder.seller_id)
    ).all()
    by_offer: dict[uuid.UUID, int] = {}
    by_seller: dict[uuid.UUID, int] = {}
    for offer_id, seller_id, pieces in waiting:
        by_offer[offer_id] = by_offer.get(offer_id, 0) + int(pieces)
        by_seller[seller_id] = by_seller.get(seller_id, 0) + int(pieces)
    return by_offer, by_seller


def above_the_pieces(
    db: Session, whose: Any, room: limits.Room, lines: Sequence[Line]
) -> TooMany | None:
    """The per-offer and per-shop unit limits (H2, D-099) for any one buyer: an account, a guest's phone
    number (D-108), or a browser (D-208)."""
    if room.of_product is None or room.of_shop is None:
        return None
    by_offer, by_seller = waiting_pieces(db, whose)
    for group in group_by_seller(lines):
        seller, store = group[0].seller, group[0].store
        wanted: dict[uuid.UUID, int] = {}
        for line in group:
            wanted[line.counts_as] = wanted.get(line.counts_as, 0) + line.item.quantity
            if by_offer.get(line.counts_as, 0) + wanted[line.counts_as] > room.of_product:
                return TooMany(False, room.of_product, line.offer.id, store.slug)
        if by_seller.get(seller.id, 0) + sum(wanted.values()) > room.of_shop:
            return TooMany(True, room.of_shop, group[0].offer.id, store.slug)
    return None


def _refuse_above_unconfirmed_for(
    db: Session, whose: Any, quote: Quote, room: limits.Room, *, phone: str | None,
    language: limits.Language,
) -> None:  # fmt: skip
    found = above_the_pieces(db, whose, room, quote.lines)
    if found is None:
        return
    if found.of_shop:
        raise limits.too_many_pieces(
            "unconfirmed_store_limit",
            "With an unconfirmed phone number you have ordered as many items from this shop as "
            f"{BRAND} allows before it answers. Confirm your number, or wait for the shop.",
            of_shop=True, limit=found.limit, room=room, language=language, phone=phone,
            details={"store_slug": found.store_slug},
        )  # fmt: skip
    raise limits.too_many_pieces(
        "unconfirmed_offer_limit",
        f"With an unconfirmed phone number you have ordered as many of this item as {BRAND} allows "
        "before the shop answers. Confirm your number, or wait for the shop.",
        of_shop=False, limit=found.limit, room=room, language=language, phone=phone,
        details={"offer_id": str(found.offer_id)},
    )  # fmt: skip


def _refuse_more_than_the_shop_gives(lines: Sequence[Line]) -> None:
    """A shop may say how many of a product one order takes at most (D-215), all its sizes together."""
    beyond = beyond_the_most(lines)
    for found in [line for line in lines if line.offer.id in beyond]:
        raise Conflict(
            "most_per_order",
            "The shop gives only so many of this product in one order.",
            details={
                "offer_id": str(found.offer.id), "limit": found.offer.most_per_order,
                "unit": found.product.unit,
            },
        )  # fmt: skip


def beyond_the_most(lines: Sequence[Line]) -> set[uuid.UUID]:
    """The offers of products of which the order would take more than their shop gives in one (D-215)."""
    wanted: dict[uuid.UUID, int] = {}
    for line in lines:
        wanted[line.counts_as] = wanted.get(line.counts_as, 0) + line.item.quantity
    return {
        line.offer.id
        for line in lines
        if line.offer.most_per_order is not None
        and wanted[line.counts_as] > line.offer.most_per_order
    }


# -- what one browser, and a whole address, may have open (D-208) ---------------------------


@dataclass(frozen=True, slots=True)
class _Unproved:
    """Somebody whose number no account of MarkX has confirmed: a guest, or an account without one
    (D-119), before the sellers are locked."""

    guest: bool
    browser: bytes | None
    # The guest's cart, which the same browser keeps after an order: whoever leaves out the one cookie
    # alone is known by the other.
    cart: bytes | None
    network: bytes
    # The number of this order was confirmed in Telegram, in this browser (`orders/number.py`): it
    # counts for that number then, and no longer for the address.
    proved: str | None
    phone: str | None
    language: limits.Language

    @property
    def code(self) -> str:
        return "guest_network_limit" if self.guest else "unconfirmed_network_limit"


def _hold_unproved(
    db: Session, *, guest: bool, phone: str | None, browser_token: str | None, ip: str | None,
    language: limits.Language, now: datetime, cart: bytes | None = None,
) -> _Unproved:  # fmt: skip
    """Counts this try against the address, and makes everybody take turns who shares a browser or an
    address. A number that Telegram confirmed waits for nobody at its address."""
    network = guest_network_hash(ip) if guest else unconfirmed_network_hash(ip)
    browser = number.browser_ref(browser_token)
    if phone is None:
        # A digital order has no number on it: one that Telegram gave this browser will do (D-215).
        proved = number.confirmed_here(db, browser, now)
    else:
        proved = phone if number.is_confirmed(db, browser, phone, now) else None
    held = _Unproved(guest, browser, cart, network, proved, phone, language)
    if browser is not None:
        _lock_guest(db, "browser", browser.hex())
    if proved is not None:
        _lock_guest(db, "proved", proved)
        return held
    limit = settings_store.get_int(db, "guest_checkout.attempts_per_ip_per_hour")
    hour = timedelta(hours=1)
    try:
        ratelimit.hit(
            f"checkout:{'guest' if guest else 'unconfirmed'}:ip:{ip or 'unknown'}", limit, hour
        )
    except RateLimited as exc:
        again_at = now + timedelta(seconds=int(exc.details["retry_after_seconds"]))
        raise crowd.address_full(
            held.code, "attempts", limit=limit, again_at=again_at, language=language,
            phone=phone,
        ) from exc  # fmt: skip
    _lock_guest(db, "network" if guest else "unconfirmed-network", network.hex())
    return held


def _refuse_above_browser_and_address(
    db: Session, who: _Unproved, quote: Quote, now: datetime, room: limits.Room
) -> None:
    """P-208-1: what one browser may have open; P-208-2 to P-208-5: what an address may."""
    places, unproved = _takes_a_place(db, now), Order.confirmed_phone_hash.is_(None)
    if who.proved is not None:
        limit = settings_store.get_int(db, "orders.max_open_direct_orders")
        of_it = Order.confirmed_phone_hash == number.number_ref(who.proved)
        if _open_orders(db, of_it, now=now) >= limit:
            raise crowd.number_full(limit, language=who.language)
        _refuse_during_guest_cancellation_cooldown(db, of_it, now)
        return
    of_browser = [
        *([Order.browser_hash == who.browser] if who.browser is not None else []),
        *([Order.guest_browser_hash == who.cart] if who.cart is not None else []),
    ]
    if of_browser:
        here = and_(or_(*of_browser), unproved)
        limit = settings_store.get_int(db, "guest_checkout.max_open_orders_per_browser")
        if _open_orders(db, here, now=now) >= limit:
            raise crowd.browser_full(limit, guest=who.guest, language=who.language, phone=who.phone)
        _refuse_during_guest_cancellation_cooldown(db, here, now)
        _refuse_above_unconfirmed_for(db, here, quote, room, phone=who.phone, language=who.language)

    def refuse(kind: str, limit: int, again_at: datetime | None) -> None:
        if again_at is not None:
            cancelled = who.guest and kind == "cancellations"
            raise crowd.address_full(
                "guest_network_cooldown" if cancelled else who.code, kind, limit=limit, again_at=again_at, language=who.language,
                phone=who.phone,
            )  # fmt: skip

    there = and_(
        Order.guest_network_hash == who.network if who.guest
        else Order.buyer_network_hash == who.network,
        unproved,
    )  # fmt: skip
    limit = settings_store.get_int(db, "guest_checkout.max_open_orders_per_ip")
    refuse("open_orders", limit, crowd.open_orders_free_at(db, there, places, limit=limit, now=now))
    limit = settings_store.get_int(db, "guest_checkout.cancellations_per_ip_per_day")
    refuse(
        "cancellations", limit,
        crowd.cancelled_free_at(
            db, there, allowed=limit, buyer=OrderStatusEvent.actor_type == ActorType.BUYER,
            not_late=OrderStatusEvent.reason.is_distinct_from(CANCELLED_LATE), now=now,
        ),
    )  # fmt: skip
    of_shop = {
        group.seller.id: sum(line.item.quantity for line in group.lines) for group in quote.groups
    }
    of_offer: dict[uuid.UUID, int] = {}
    for line in quote.lines:
        of_offer[line.counts_as] = of_offer.get(line.counts_as, 0) + line.item.quantity
    for kind, setting, wanted in (
        ("unconfirmed_offer", "guest_checkout.waiting_pieces_per_ip_and_offer", of_offer),
        ("unconfirmed_store", "guest_checkout.waiting_pieces_per_ip_and_shop", of_shop),
    ):
        limit = settings_store.get_int(db, setting)
        free = crowd.waiting_pieces_free_at(
            db, there, wanted, of_shop=wanted is of_shop, limit=limit, now=now
        )
        refuse(kind, limit, free)


# -- accounts with no confirmed phone number (D-119) -------------------------------------
#
# Since the founder's decision of 9 December 2026 anyone may make an account
# with an email address and a password. Such an account has no confirmed
# phone number until Telegram confirms one, and a confirmed email address
# (D-122) does not stand in for it, since anyone can have many: the account is
# no more known than a guest, and one person could make many. So that "each account needs its own
# verified phone number" (D.2) is not quietly lost, PROVISIONAL P-119-12, to
# be confirmed before going live: until its number is confirmed, an account
#
# - always counts as a brand-new buyer (AD-13), as a guest does, whatever
#   its age;
# - is held to the limits of its browser, which counts a guest's orders too, and to
#   those of its network address, with the guest values (D-208). The address's
#   count the orders of every such account from that address; guest orders
#   keep their own count, and an account with a confirmed number counts in
#   neither;
# - keeps every account limit too (open orders, the cancellation cool-down,
#   the units waiting, 30 checkouts an hour).
#
# Connecting Telegram confirms a number and ends all of this. So does time together with a
# delivery (D-183, PROVISIONAL P-183-2): an account that is not new any more (30 days) and to which
# one order was handed over, without an open problem, is as well known as a number is.

UNCONFIRMED_NETWORK_PURPOSE = "unconfirmed-account-network-address"


def unconfirmed_network_hash(ip: str | None) -> bytes:
    """A keyed hash of the network address an order by an account with no
    confirmed phone number came from (D-119), never the address. A caller
    with no identifiable address shares one count: fail safe, not open."""
    return keyed_hash(UNCONFIRMED_NETWORK_PURPOSE, ip or "unknown")


# -- limits for brand-new buyers (AD-13, D-108) ------------------------------------------
#
# The founder's choices of 24 November 2026, PROVISIONAL (P-108-1 to P-108-3,
# `core/settings_store.py`): a guest always counts as a brand-new buyer; a
# signed-in account counts as one for `risk.new_account_days` after it was
# created, which is 0 (no account) until the founder sets it. A brand-new
# buyer may pay at the door for orders up to a smaller total and may hold
# fewer open pay-at-the-door orders at a time. In Release 1 there is no other
# way to pay, so an order outside these limits is refused, saying why; a
# guest never gets another way to pay (C-07: pay at the door only).


def is_brand_new(db: Session, user: User, *, now: datetime) -> bool:
    """Whether this signed-in account still counts as brand-new (AD-13).

    PROVISIONAL P-108-8, to be confirmed before going live: an account's age
    counts from when the account was created (`users.created_at`), which for
    an account made by an invitation or by staff may be before its first
    sign-in; completed orders do not shorten it."""
    days = settings_store.get_int(db, "risk.new_account_days")
    return days > 0 and user.created_at > now - timedelta(days=days)


def has_received(db: Session, user: User) -> bool:
    """An order was handed over to this account, or released to it. One with an open problem is
    `disputed` and does not count, nor does one whose money went back."""
    return bool(
        db.scalar(
            select(
                exists().where(
                    SellerOrder.order_id == Order.id,
                    Order.buyer_user_id == user.id,
                    SellerOrder.status.in_(
                        (SellerOrderStatus.DELIVERED, SellerOrderStatus.COMPLETED)
                    ),
                )
            )
        )
    )


def has_open_problem(db: Session, user: User) -> bool:
    """One was handed over, and its problem is not settled yet."""
    return bool(
        db.scalar(
            select(
                exists().where(
                    SellerOrder.order_id == Order.id,
                    Order.buyer_user_id == user.id,
                    SellerOrder.status == SellerOrderStatus.DISPUTED,
                )
            )
        )
    )


def is_known(db: Session, user: User, *, now: datetime) -> bool:
    """Whether this account has the limits of one with a confirmed phone number (D-119, D-183)."""
    if user.phone is not None:
        return True
    return not is_brand_new(db, user, now=now) and has_received(db, user)


def limited_as_new(db: Session, user: User, now: datetime) -> bool:
    """Whether the smaller limits of a new buyer hold for this account now, as `place_order` asks it: a page
    says so before anything is filled in (D-212)."""
    return limits.new_until(db, user, now) is not None or not is_known(db, user, now=now)


def _refuse_above_new_buyer_value(
    quote: Quote,
    room: limits.Room,
    *,
    who: limits.Who,
    language: limits.Language,
    phone: str | None,
) -> None:
    # Above what holds for everybody the order is refused as everybody's (`_refuse_above_order_value`).
    if room.at_most < room.everybody_at_most and quote.grand_total.amount > room.at_most:
        raise limits.too_large(
            Money(room.at_most), who=who, language=language, room=room, phone=phone,
            total=quote.grand_total.amount,
        )  # fmt: skip


def _refuse_above_new_buyer_caps(
    quote: Quote, room: limits.Room, *, open_orders: int, who: limits.Who,
    language: limits.Language, orders: Callable[[], list[limits.OpenOrder]], phone: str | None,
) -> None:  # fmt: skip
    _refuse_above_new_buyer_value(quote, room, who=who, language=language, phone=phone)
    # Whoever has confirmed the number has as many as everybody else (`_refuse_too_many_open_orders`).
    if open_orders >= room.open_orders < (room.confirmed_orders or 0):
        raise limits.too_many(
            "new_buyer_too_many_open_orders",
            "As a new buyer you can have only a few open orders at a time for now. Wait until "
            "one is handed over, then order again.",
            limit=room.open_orders, who=who, orders=orders(), language=language, room=room,
            phone=phone,
        )  # fmt: skip


# What the buyer read of each shop's delivery before pressing "Place order": its price in santim and
# the hours in which it was promised, by the shop's link name (D-180).
Read = Mapping[str, tuple[int, int | None]]


def place_order(
    db: Session,
    user: User,
    *,
    address_id: uuid.UUID | None,
    pick_up: PicksUp | None = None,
    deliveries: Mapping[str, str],
    payment_method: str,
    expected_total_santim: int,
    idempotency_key: str,
    read: Read | None = None,
    language: limits.Language | None = None,
    channel: str = "web",
    ip: str | None = None,
    browser_token: str | None = None,
    now: datetime | None = None,
) -> tuple[Order, bool]:
    """Turn the buyer's cart into one order with a seller order per seller.
    A cart of digital items (D-115) needs no address (`address_id` None), nor does one whose every
    part is picked up at its shop (`pick_up`: who comes for it, D-187).
    `ip` is the network address the request came from, and `browser_token` the browser's cookie:
    they count only for an account with no confirmed phone number (D-119, D-208). `language`: that
    of the page, for the words of a refusal (`limits`).

    Returns the order and whether it already existed: the same idempotency key
    sent again returns the first order and changes nothing. Any refusal raises,
    and the caller's rollback undoes every stock hold taken so far.
    """
    now = now or _now()
    # The cart row is the buyer's lock: two submissions wait for each other,
    # so the second one finds the order the first one made.
    cart = user_cart(db, user.id, create=True, lock=True)
    assert cart is not None
    existing = db.scalar(
        select(Order).where(
            Order.buyer_user_id == user.id, Order.idempotency_key == idempotency_key
        )
    )
    if existing is not None:
        return existing, True
    if user.status != UserStatus.ACTIVE:
        raise PermissionDenied("account_not_active", "This account cannot place orders.")
    _refuse_while_it_goes(db, user.id)
    said_in: limits.Language = language or ("en" if user.language == "en" else "am")
    # D-119: no confirmed phone number, so counted per browser and per network address too.
    known = is_known(db, user, now=now)
    phone = None if cart_is_digital(db, cart.id) else _number_of(db, user, address_id, pick_up)
    unproved = None if known else _hold_unproved(
        db, guest=False, phone=phone, browser_token=browser_token, ip=ip, language=said_in, now=now
    )  # fmt: skip

    quote = build_quote(
        db, user, cart, address_id=address_id, pick_up=pick_up, deliveries=deliveries, lock=True,
        language=said_in, browser_token=browser_token, now=now,
    )  # fmt: skip
    _refuse_changed_quote(quote, expected_total_santim, read)
    _refuse_cash_for_transport(quote, payment_method)
    if quote.is_digital and payment_method not in DIGITAL_PAYMENT_METHODS:
        raise ValidationFailed(
            "digital_payment_method",
            "A digital item is paid to the shop directly before it is released: by Telebirr, "
            "bank transfer or EthQR.",
            details={"methods": list(DIGITAL_PAYMENT_METHODS)},
        )
    own = set(
        db.scalars(
            select(SellerMember.seller_id).where(
                SellerMember.user_id == user.id,
                SellerMember.is_active,
                SellerMember.seller_id.in_([group.seller.id for group in quote.groups]),
            )
        )
    )
    if own:
        raise PermissionDenied(
            "own_store",
            "You cannot order from a store you work for.",
            details={
                "store_slugs": sorted(g.store.slug for g in quote.groups if g.seller.id in own)
            },
        )
    _refuse_above_order_value(db, quote)
    new_until = limits.new_until(db, user, now)
    has_a_name = known or user.phone is not None or has_received(db, user)
    # Telegram gave the number: to the account, or for this order (D-215).
    confirmed = user.phone is not None or (unproved is not None and unproved.proved is not None)
    room = limits.room(db, new=new_until is not None, known=known, confirmed=confirmed)
    who = limits.Who(
        new_until=new_until, known=has_a_name,
        problem_open=not has_a_name and has_open_problem(db, user), confirmed=confirmed,
    )  # fmt: skip

    def still_open() -> list[limits.OpenOrder]:
        return _open_ones(db, Order.buyer_user_id == user.id, now)

    open_orders = open_order_count(db, user.id, now=now)
    small = unproved is not None or new_until is not None
    if not small:
        _refuse_too_many_open_orders(db, open_orders, who=who, orders=still_open, language=said_in)
    # AD-13 (D-108): a brand-new account's own, smaller limits, for the
    # days `risk.new_account_days` says (F-27); always, like a guest, for an
    # account with no confirmed phone number (D-119). Smaller still where nobody has
    # confirmed the number (D-215).
    else:
        _refuse_above_new_buyer_caps(
            quote, room, open_orders=open_orders, who=who, orders=still_open, language=said_in,
            phone=phone,
        )  # fmt: skip
        _refuse_too_many_open_orders(db, open_orders, who=who, orders=still_open, language=said_in)
    _refuse_during_cancellation_cooldown(db, user, now)
    _refuse_above_unconfirmed_for(
        db, Order.buyer_user_id == user.id, quote, room, phone=phone, language=said_in
    )
    if unproved is not None:
        _refuse_above_browser_and_address(db, unproved, quote, now, room)

    order = _write_order(
        db, quote, now=now, buyer_user_id=user.id, guest=None, payment_method=payment_method,
        idempotency_key=idempotency_key, channel=channel, language=user.language,
        unproved=unproved,
        # Something digital has no number on it, and takes any that was confirmed in this browser (D-215).
        number_confirmed=True if unproved is not None and unproved.proved is not None
        else None if phone is None
        else phone == user.phone or _proved(db, unproved, browser_token, phone, now),
    )  # fmt: skip
    notifications.notify(
        db, user.id, "order.placed",
        {
            "order_id": str(order.id),
            "order_code": order.code,
            # The page that opens from a Telegram or SMS message without sign-in (D.14).
            "tracking_path": issue_tracking_link(order, now=now).path,
            **_when_it_is_answered(db, quote, now),
        },
    )  # fmt: skip
    clear_cart(db, cart)
    db.flush()
    return order, False


def _number_of(
    db: Session, user: User, address_id: uuid.UUID | None, pick_up: PicksUp | None
) -> str | None:
    """The number that will stand on the order."""
    if pick_up is not None:
        return pick_up.phone
    return db.scalar(
        select(Address.phone).where(Address.id == address_id, Address.user_id == user.id)
    )


def _proved(
    db: Session, unproved: _Unproved | None, browser_token: str | None, phone: str, now: datetime
) -> bool:
    """Whether the number on the order was confirmed in Telegram, also where no limit asked for it: an
    account that is known may have its goods brought to somebody with another number."""
    if unproved is not None:
        return unproved.proved is not None
    return number.is_confirmed(db, number.browser_ref(browser_token), phone, now)


def _when_it_is_answered(db: Session, quote: Quote, now: datetime) -> dict[str, Any]:
    """For the message of an order at a shop that is closed now (D-171): when it opens. Nothing
    about a shop that has not said its hours, as on the pages."""
    said = opening.openings(db, [group.seller.id for group in quote.groups], now).values()
    opens = [one.opens_at for one in said if one is not None and one.opens_at is not None]
    if not opens:
        return {}
    return {"opens_at": max(opens).isoformat(), "one_shop": len(quote.groups) == 1}


def _refuse_changed_quote(quote: Quote, expected_total_santim: int, read: Read | None) -> None:
    """Nobody orders at a sum, or for days, that they did not read, also when a shop changes its
    delivery in that minute (D-180). `read`: None from a page that was opened before MarkX sent
    it; then the total alone is compared."""
    if quote.price_changes:
        raise Conflict(
            "price_changed",
            "A price changed since you last looked. Check your cart and try again.",
            details={"items": quote.price_changes},
        )
    changed = [
        group.store.slug
        for group in quote.groups
        if read is not None
        and group.delivery.method != DeliveryMode.DIGITAL
        and read.get(group.store.slug) != (group.delivery.fee.amount, group.delivery.promised_hours)
    ]
    if changed:
        raise Conflict(
            "delivery_changed",
            "The price or the days of a delivery changed since you read them. Read your order "
            "again.",
            details={"store_slugs": changed},
        )
    # The total the buyer agreed to on the review step. It is compared, never
    # used: a browser that sends a lower figure is refused, not obeyed.
    if expected_total_santim != quote.grand_total.amount:
        raise Conflict(
            "total_changed",
            "The total is not what you were shown. Check your order and try again.",
            details={"total_santim": quote.grand_total.amount},
        )


def _refuse_cash_for_transport(quote: Quote, payment_method: str) -> None:
    """A bus hands no money back. The buyer looks at the goods where they arrive and pays the shop by
    phone, never before (D-087, D-180)."""
    if payment_method == "cash" and quote.by_transport:
        raise ValidationFailed(
            "cash_not_by_transport",
            "What comes by bus or another transport is not paid in cash. Once you have looked at "
            "the goods, you pay the shop by Telebirr or bank transfer.",
            details={"store_slugs": [group.store.slug for group in quote.by_transport]},
        )


def _refuse_above_order_value(db: Session, quote: Quote) -> None:
    if quote.grand_total.amount > settings_store.get_int(db, "orders.max_order_value_santim"):
        raise Conflict("order_too_large", f"This order is above the largest total {BRAND} accepts.")


def _refuse_too_many_open_orders(
    db: Session, open_orders: int, *, who: limits.Who, language: limits.Language,
    orders: Callable[[], list[limits.OpenOrder]],
) -> None:  # fmt: skip
    limit = settings_store.get_int(db, "orders.max_open_direct_orders")
    if open_orders >= limit:
        raise limits.too_many(
            "too_many_open_orders", "Finish or cancel an open order before placing another.",
            limit=limit, who=who, orders=orders(), language=language,
        )  # fmt: skip


@dataclass(frozen=True, slots=True)
class _Guest:
    """What a guest's order carries instead of an account (D-108)."""

    phone: str
    network_hash: bytes
    browser_hash: bytes


def _buyer(db: Session, user_id: uuid.UUID | None) -> User:
    user = db.get(User, user_id) if user_id is not None else None
    assert user is not None, "a digital order always has an account (D-115)"
    return user


def _write_order(
    db: Session,
    quote: Quote,
    *,
    now: datetime,
    buyer_user_id: uuid.UUID | None,
    guest: _Guest | None,
    payment_method: str,
    idempotency_key: str,
    channel: str,
    language: str,
    unproved: _Unproved | None = None,
    number_confirmed: bool | None = None,
) -> Order:
    """G.5 steps 3 to 7 for a priced, checked quote: the stock holds, then the
    order, its seller orders, lines, reservations, shipments, payment intents
    and first events, and each shop's alert. The buyer is an account or a
    guest, never both (`ck_orders_one_buyer`); the shops see the same order
    either way."""
    # Step 3: hold stock for every line, in ascending offer id order, before
    # anything else is written. One line short ends the whole order. An item
    # made to order (D-114) is made for this buyer, and a digital item
    # (D-115) has no shelf: no stock is held for either.
    item_ids = {line.offer.id: uuid7() for line in quote.lines}
    stocked = [line for line in quote.lines if not line.offer.unstocked]
    for line in sorted(stocked, key=lambda held: held.offer.id):
        if not offers.hold_stock(
            db, line.offer.id, line.item.quantity, reference_type="order_item",
            reference_id=item_ids[line.offer.id], actor_user_id=buyer_user_id,
        ):  # fmt: skip
            raise Conflict(
                "out_of_stock",
                "An item in your cart just sold out.",
                details={"offer_id": str(line.offer.id), "requested": line.item.quantity},
            )

    # The time to answer runs only while the shop is open (D-171).
    window = settings_store.get_int(db, "orders.response_window_minutes")
    after_opening = settings_store.get_int(db, "orders.after_opening_minutes")
    longest, _ = opening.longest_wait(db)
    hours = opening.hours_of(db, [group.seller.id for group in quote.groups])
    order = Order(
        id=uuid7(),
        code=_new_code(db),
        buyer_user_id=buyer_user_id,
        guest_phone=guest.phone if guest else None,
        guest_network_hash=guest.network_hash if guest else None,
        guest_browser_hash=guest.browser_hash if guest else None,
        # D-119: an account with no confirmed phone number, counted per address.
        buyer_network_hash=unproved.network if unproved and guest is None else None,
        # D-208: what its browser has open, or what the number has that Telegram confirmed.
        browser_hash=unproved.browser if unproved else None,
        confirmed_phone_hash=number.number_ref(unproved.proved)
        if unproved and unproved.proved
        else None,
        number_confirmed=number_confirmed,
        # Release 1 has only direct payment, at the door; for a guest the
        # database holds it too (`ck_orders_guest_pays_at_the_door`).
        payment_mode=PaymentMode.DIRECT.value,
        items_total_santim=quote.items_total.amount,
        delivery_total_santim=quote.delivery_total.amount,
        grand_total_santim=quote.grand_total.amount,
        # A digital order (D-115) goes to no address and no zone.
        address_snapshot=_snapshot(db, quote, buyer_user_id),
        delivery_zone_id=quote.zone.id
        if quote.zone is not None
        else (None if quote.is_digital else _zone_of_the_shop(db, quote.groups[0].seller)),
        is_digital=quote.is_digital,
        channel=channel,
        language=language,
        idempotency_key=idempotency_key,
    )
    db.add(order)
    db.flush()

    copies: dict[uuid.UUID, _ProductCopy] = {}
    seller_orders: list[SellerOrder] = []
    for index, group in enumerate(quote.groups, start=1):
        seller_order = SellerOrder(
            id=uuid7(),
            order_id=order.id,
            seller_id=group.seller.id,
            status=SellerOrderStatus.PLACED.value,
            items_total_santim=group.items_total.amount,
            delivery_fee_santim=group.delivery.fee.amount,
            total_santim=group.total.amount,
            response_deadline=hours[group.seller.id].answer_until(
                now, window, after_opening, longest
            ),
        )
        db.add(seller_order)
        db.flush()
        seller_orders.append(seller_order)
        for line in group.lines:
            product = line.product
            if product.id not in copies:
                copies[product.id] = _product_copy(db, product)
            copy = copies[product.id]
            label_am, label_en = copy.variant_labels.get(line.variant.id, ("", ""))
            rate = commission_rate(
                db, payment_kind="direct", seller=group.seller,
                category_id=product.category_id, at=now,
            )  # fmt: skip
            db.add(
                OrderItem(
                    id=item_ids[line.offer.id],
                    seller_order_id=seller_order.id,
                    offer_id=line.offer.id,
                    product_id=product.id,
                    variant_id=line.variant.id,
                    # The line's own copy: it never reads the catalogue again (G.8 rule 4).
                    title_am=copy.title_am,
                    title_en=copy.title_en,
                    variant_label_am=label_am,
                    variant_label_en=label_en,
                    condition=line.offer.condition,
                    warranty_months=line.offer.warranty_months,
                    unit_price_santim=line.price.amount,
                    quantity=line.item.quantity,
                    unit=product.unit,
                    line_total_santim=line.total.amount,
                    commission_bps=rate.bps,
                    # The rule and its cap travel with the rate (D-099).
                    commission_rule_id=rate.rule_id,
                    commission_cap_santim=rate.cap_santim,
                    # Made to order (D-114): what the buyer asked for, and the
                    # days the shop said it needs, as they were at ordering.
                    made_to_order_days=line.offer.made_to_order_days,
                    buyer_note=line.item.note if line.offer.made_to_order_days else None,
                    # A digital item (D-115): how it reaches the buyer.
                    digital_delivery=line.offer.digital_delivery,
                )
            )
        db.flush()
        for line in group.lines:
            if line.offer.unstocked:
                continue  # nothing held, so nothing to reserve
            # One reservation beside each hold (D-030). It expires with the
            # seller's response window; the worker returns the stock after it.
            db.add(
                InventoryReservation(
                    offer_id=line.offer.id,
                    order_item_id=item_ids[line.offer.id],
                    quantity=line.item.quantity,
                    expires_at=seller_order.response_deadline,
                )
            )
        db.add(
            Shipment(
                seller_order_id=seller_order.id,
                mode=group.delivery.method.value,
                fee_santim=group.delivery.fee.amount,
                promised_hours=group.delivery.promised_hours,
                to_other_town=group.delivery.to_other_town,
            )
        )
        # What is due to this seller, paid to the seller directly. MarkX
        # records it and never holds the money (blueprint J.1).
        db.add(
            PaymentIntent(
                order_id=order.id,
                seller_order_id=seller_order.id,
                reference=f"{order.code}-{index}",
                amount_santim=group.total.amount,
                method=payment_method,
            )
        )
        db.add(
            OrderStatusEvent(
                seller_order_id=seller_order.id,
                from_status=None,
                to_status=SellerOrderStatus.PLACED.value,
                actor_type=ActorType.BUYER.value,
                actor_user_id=buyer_user_id,
                occurred_at=func.clock_timestamp(),
            )
        )
        db.flush()
        # D-208: the shop hears with it that nobody has confirmed the number.
        call_first = {texts.CALL_FIRST_PARAM: True} if number_confirmed is False else {}
        _notify_seller(db, seller_order, order, "order.placed_for_seller", **call_first)
        if index == 1:  # one order, also when several shops have a part of it
            staff_events.note_order(db, StaffEventKind.ORDER_CAME, seller_order)
    return order


# -- guest checkout (C-07, D-108) ----------------------------------------------------------
#
# Sign-in is Telegram only (SI-1), so a buyer without Telegram, or anyone while
# Telegram is blocked, orders as a guest: a name, a delivery address and a
# phone number, typed at checkout. The founder's rules (24 November 2026):
#
# - The number is NOT confirmed, so a guest order never opens, joins or
#   reveals the account that has that number. It belongs to no account: no
#   account is made, found or signed in, nothing of an account is read, no
#   account's limits count it and it counts against none, no message goes to
#   anyone about it but the shop. Every answer is the same whether the
#   number has an account or not.
# - Pay at the door only: a direct order, delivered to the door (collection
#   only once operations allow it), never paid in advance.
# - The buying limits and the bot check apply, counted per phone number and
#   per network address; a guest always counts as a brand-new buyer (AD-13).
# - The guest gets the secure tracking link, and may keep the order in Telegram
#   or at an email address (`kept`, D-167): no session, no order list, no
#   problem report, no review.
# - The shop sees exactly what it sees for a signed-in buyer.
#
# PROVISIONAL P-108-6, to be confirmed before going live: the per-number and
# per-address counts use the existing limits' own values (3 open orders, 5
# units of an offer and 10 of a shop waiting for the shop's answer, 30
# checkouts an hour per number), except the two per-address settings of
# P-108-4 and P-108-5; an address is the exact network address the request
# came from, kept only as a keyed hash; the cancellation cool-down never
# applies, because a guest cannot cancel.
#
# Locks, in the order of the module docstring with two advisory locks after
# the cart: the browser's cart, then the guest's phone number, then the
# network address, then sellers, offers and stock as for every order.

GUEST_NETWORK_PURPOSE = "guest-network-address"
GUEST_CHECKOUTS_PER_PHONE_PER_HOUR = 30  # as for an account (`checkout:{user}`)


def _refuse_while_guest_checkout_is_off(db: Session) -> None:
    if not settings_store.get_bool(db, "guest_checkout.enabled"):
        raise PermissionDenied(
            "guest_checkout_off", "Ordering as a guest is switched off. Sign in to order."
        )


def guest_network_hash(ip: str | None) -> bytes:
    """A keyed hash of the network address a guest order came from: enough to
    count guest orders per address, without keeping the address. A caller
    with no identifiable address shares one count: fail safe, not open."""
    return keyed_hash(GUEST_NETWORK_PURPOSE, ip or "unknown")


def anonymous_cart_for_update(db: Session, token: str) -> Cart | None:
    """A visitor's cart, locked: one browser's guest checkouts take turns."""
    return db.scalar(
        select(Cart).where(Cart.anon_token_hash == hash_token(token)).with_for_update()
    )


def _lock_guest(db: Session, kind: str, key: str) -> None:
    db.execute(
        text("select pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"guest-checkout:{kind}:{key}"},
    )


def place_guest_order(
    db: Session,
    *,
    cart_token: str,
    guest_fields: Mapping[str, Any],
    ip: str | None,
    bot_token: str | None,
    deliveries: Mapping[str, str],
    payment_method: str,
    expected_total_santim: int,
    idempotency_key: str,
    language: str,
    read: Read | None = None,
    browser_token: str | None = None,
    now: datetime | None = None,
) -> tuple[Order, bool]:
    """Turn a visitor's cart into a guest order (C-07, D-108).

    `guest_fields` are `guest_address`'s arguments, checked only after the
    repeat test below. Returns the order and whether it already existed: the
    same idempotency key sent again from the same browser returns the first
    order, before anything else (the bot check's one-time token was used by
    the first). Any refusal raises, and the caller's rollback undoes every
    stock hold taken so far."""
    now = now or _now()
    _refuse_while_guest_checkout_is_off(db)
    cart = anonymous_cart_for_update(db, cart_token)
    if cart is None or cart.anon_token_hash is None:
        raise ValidationFailed("cart_empty", "Your cart is empty.")
    browser_hash = cart.anon_token_hash
    existing = db.scalar(
        select(Order).where(
            Order.guest_browser_hash == browser_hash, Order.idempotency_key == idempotency_key
        )
    )
    if existing is not None:
        return existing, True
    guest = guest_address(db, **guest_fields)
    if not get_bot_check(GUEST_CHECKOUT_ACTION).verify(bot_token, ip):
        raise PermissionDenied("bot_check_failed", "We could not confirm you are a person.")
    hour = timedelta(hours=1)
    ratelimit.hit(f"checkout:guest:phone:{guest.phone}", GUEST_CHECKOUTS_PER_PHONE_PER_HOUR, hour)
    _lock_guest(db, "phone", guest.phone)
    said_in: limits.Language = "en" if language == "en" else "am"
    unproved = _hold_unproved(
        db, guest=True, phone=guest.phone, browser_token=browser_token, ip=ip, language=said_in,
        now=now, cart=browser_hash,
    )  # fmt: skip

    quote = build_guest_quote(
        db, cart, guest, deliveries=deliveries, lock=True, language=said_in,
        browser_token=browser_token, now=now,
    )  # fmt: skip
    _refuse_changed_quote(quote, expected_total_santim, read)
    _refuse_cash_for_transport(quote, payment_method)
    _refuse_above_order_value(db, quote)
    # Counted over guest orders only: never an account's, whatever its number. Whoever confirmed that the
    # number is theirs is not held up by a stranger who typed it somewhere else (D-208).
    by_phone = Order.guest_phone == guest.phone
    if unproved.proved is not None:
        by_phone = and_(
            by_phone,
            or_(
                Order.confirmed_phone_hash.is_not(None),
                Order.guest_browser_hash == browser_hash,
                *([Order.browser_hash == unproved.browser] if unproved.browser else []),
            ),
        )
    open_orders = _open_orders(db, by_phone, now=now)

    def still_open() -> list[limits.OpenOrder]:
        return _open_ones(db, by_phone, now, browser=browser_hash)

    confirmed = unproved.proved is not None
    who = limits.Who(guest=True, confirmed=confirmed)
    # A guest always counts as a brand-new buyer (AD-13).
    room = limits.room(db, new=True, known=False, confirmed=confirmed)
    _refuse_above_new_buyer_caps(
        quote, room, open_orders=open_orders, who=who, orders=still_open, language=said_in,
        phone=guest.phone,
    )  # fmt: skip
    _refuse_too_many_open_orders(db, open_orders, who=who, orders=still_open, language=said_in)
    # The cancellation cool-down (D-099) counts a buyer's own cancellations.
    # A guest may cancel since F-28 (D-109), so it counts per number (PROVISIONAL P-109-1), and per
    # browser (D-208).
    _refuse_during_guest_cancellation_cooldown(db, by_phone, now)
    _refuse_above_unconfirmed_for(db, by_phone, quote, room, phone=guest.phone, language=said_in)
    _refuse_above_browser_and_address(db, unproved, quote, now, room)

    order = _write_order(
        db, quote, now=now, buyer_user_id=None,
        guest=_Guest(phone=guest.phone, network_hash=unproved.network, browser_hash=browser_hash),
        payment_method=payment_method, idempotency_key=idempotency_key, channel="web",
        language=language, unproved=unproved, number_confirmed=unproved.proved is not None,
    )  # fmt: skip
    clear_cart(db, cart)
    db.flush()
    return order, False


# PROVISIONAL P-128-3: how long the browser a guest ordered with gets the
# order's link again (D-128).
GUEST_LINK_AGAIN = timedelta(minutes=30)


def guest_order_again(
    db: Session, *, cart_token: str, idempotency_key: str, now: datetime | None = None
) -> Order:
    """The order a guest placed a moment ago, for a page that was loaded
    again, or whose answer was lost with the connection (D-128). The link is
    the only way to it, until the guest keeps the order somewhere (D-167).

    It takes two things together: this browser's cart cookie, which no script
    can read, and the key the order was placed with, which only the tab that
    placed it has. So on a phone others use too, another tab finds nothing;
    and after `GUEST_LINK_AGAIN` nobody does. Nor is an order that was
    cancelled as a whole found again: "is placed" is no longer so, and the
    page is there for the next one. One answer for everything else."""
    now = now or _now()
    cart = cart_for_token(db, cart_token)
    order = (
        db.scalar(
            select(Order).where(
                Order.guest_browser_hash == cart.anon_token_hash,
                Order.idempotency_key == idempotency_key,
                Order.created_at > now - GUEST_LINK_AGAIN,
                exists().where(
                    SellerOrder.order_id == Order.id,
                    SellerOrder.status != SellerOrderStatus.CANCELLED.value,
                ),
            )
        )
        if cart is not None and cart.anon_token_hash is not None
        else None
    )
    if order is None:
        raise NotFound("order_not_found", "That order was not found.")
    return order


# -- moving a seller order (G.6) -------------------------------------------------------


def _move(
    db: Session,
    seller_order: SellerOrder,
    to: SellerOrderStatus,
    *,
    actor_type: ActorType,
    actor_user_id: uuid.UUID | None,
    reason: str | None,
    now: datetime,
) -> None:
    """The one place a seller order changes status. Only the arrows of the
    state diagram are allowed, and every move writes its event (D.11)."""
    current = seller_order.status
    if not move_allowed(current, to.value):
        raise Conflict(
            "order_move_not_allowed", f"An order that is {current} cannot become {to.value}."
        )
    seller_order.status = to.value
    if to == SellerOrderStatus.CONFIRMED:
        seller_order.confirmed_at = now
        hours = opening.hours_of(db, [seller_order.seller_id])[seller_order.seller_id]
        placed_at = seller_order.created_at
        seller_order.answer_minutes = max(round(hours.counted_minutes(placed_at, now)), 0)
    if to in CLOSED_WITH_REASON:
        seller_order.closed_reason = reason
    db.add(
        OrderStatusEvent(
            seller_order_id=seller_order.id,
            from_status=current,
            to_status=to.value,
            actor_type=actor_type.value,
            actor_user_id=actor_user_id,
            reason=reason,
            # The wall clock, so two moves in one transaction keep their order (D-028).
            occurred_at=func.clock_timestamp(),
        )
    )
    db.flush()


def hold_counts(
    db: Session, seller_order_ids: Collection[uuid.UUID], others: Collection[uuid.UUID] = ()
) -> None:
    """Every count that these orders can still change, locked in the order in which everybody locks
    them: of what was ordered, of what is held for it or in its place, and of the `others` of the same
    shop. A shop locks all sizes of a product at once (D-209), so the order matters."""
    if not seller_order_ids:
        return
    of_them = OrderItem.seller_order_id.in_(list(seller_order_ids))
    touched = {
        *others,
        *db.scalars(select(OrderItem.offer_id).where(of_them)),
        *db.scalars(
            select(InventoryReservation.offer_id)
            .join(OrderItem, OrderItem.id == InventoryReservation.order_item_id)
            .where(of_them, InventoryReservation.status == "held")
        ),
        *db.scalars(
            select(DisputeItem.other_offer_id)
            .join(OrderItem, OrderItem.id == DisputeItem.order_item_id)
            .where(of_them, DisputeItem.other_offer_id.is_not(None))
        ),
    }
    db.scalars(
        select(Inventory)
        .join(Offer, Offer.id == Inventory.offer_id)
        .where(
            Inventory.offer_id.in_(touched),
            Offer.seller_id.in_(
                select(SellerOrder.seller_id).where(SellerOrder.id.in_(list(seller_order_ids)))
            ),
        )
        .order_by(Inventory.offer_id)
        .with_for_update(of=Inventory)
        .execution_options(populate_existing=True)
    ).all()


def _release_everything(
    db: Session,
    seller_order_ids: Sequence[uuid.UUID],
    *,
    actor_type: ActorType,
    actor_user_id: uuid.UUID | None,
    now: datetime,
) -> None:
    """Give back the stock held for these seller orders and close what hung on
    them. The caller holds the seller orders' locks. Shipments not yet on the
    road are cancelled first, each with its tracking event, then releases run
    in ascending offer id order across all of them."""
    if not seller_order_ids:
        return
    waiting = db.scalars(
        select(Shipment)
        .where(
            Shipment.seller_order_id.in_(seller_order_ids),
            Shipment.status.in_((ShipmentStatus.PENDING, ShipmentStatus.READY)),
        )
        .order_by(Shipment.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    for shipment in list(waiting):
        _track(db, shipment, ShipmentStatus.CANCELLED, actor_type=actor_type, actor_user_id=actor_user_id)  # fmt: skip
    held = db.scalars(
        select(InventoryReservation)
        .join(OrderItem, OrderItem.id == InventoryReservation.order_item_id)
        .where(
            OrderItem.seller_order_id.in_(seller_order_ids),
            InventoryReservation.status == "held",
        )
        .order_by(InventoryReservation.offer_id, InventoryReservation.id)
        .with_for_update(of=InventoryReservation)
    )
    for reservation in held:
        offers.release_stock(
            db, reservation.offer_id, reservation.quantity, reference_type="order_item",
            reference_id=reservation.order_item_id, actor_user_id=actor_user_id,
        )  # fmt: skip
        reservation.status = "released"
        reservation.closed_at = now
    db.flush()
    db.execute(
        update(PaymentIntent)
        .where(
            PaymentIntent.seller_order_id.in_(seller_order_ids),
            PaymentIntent.status == IntentStatus.PENDING,
        )
        .values(status=IntentStatus.CANCELLED.value)
    )


def _parent(db: Session, seller_order: SellerOrder) -> Order:
    order = db.get(Order, seller_order.order_id)
    assert order is not None
    return order


def seller_respond(
    db: Session,
    seller: Seller,
    member: SellerMember,
    seller_order_id: uuid.UUID,
    *,
    accept: bool,
    reason: str | None = None,
    ready_by: date | None = None,
    now: datetime | None = None,
) -> SellerOrder:
    """The seller confirms or declines its part of an order (G.7).

    Only a member whose role handles orders, only for this seller's own order,
    only while it is `placed` and inside the response window. A decline gives
    the stock back.

    A part with an item made to order (D-114) is confirmed with the day it
    will be ready (`ready_by`, Addis Ababa time, from today to
    MADE_TO_ORDER_MAX_DAYS days ahead), which the buyer sees. The shop then
    has that day and the usual fulfilment days after it to hand it over;
    any stock held for the part's other items is kept as long.
    """
    now = now or _now()
    if not seller_can(member.role, SellerCapability.HANDLE_ORDERS):
        raise PermissionDenied("permission_denied", "Your role in this store does not allow this.")
    seller_order = db.scalar(
        select(SellerOrder)
        .where(SellerOrder.id == seller_order_id, SellerOrder.seller_id == seller.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    if seller_order is None:
        raise NotFound("order_not_found", "That order was not found.")
    if seller_order.status != SellerOrderStatus.PLACED:
        raise Conflict("order_not_awaiting_response", "This order is no longer waiting for you.")
    if now >= seller_order.response_deadline:
        raise Conflict("response_window_closed", "The time to answer this order has passed.")
    order = _parent(db, seller_order)
    if accept:
        if seller.status != SellerStatus.ACTIVE:
            raise Conflict("seller_not_active", "Your store must be active to confirm orders.")
        if order.is_digital:
            # Where the buyer pays, kept with the order (D-132).
            paying.keep_where_to_pay(db, seller, seller_order)
        made_to_order = db.scalar(
            select(func.count())
            .select_from(OrderItem)
            .where(
                OrderItem.seller_order_id == seller_order.id,
                OrderItem.made_to_order_days.is_not(None),
            )
        )
        hold_days = settings_store.get_int(db, "orders.fulfilment_hold_days")
        # The stock stays held while the order is packed and delivered.
        hold_until = now + timedelta(days=hold_days)
        if made_to_order:
            today = now.astimezone(ADDIS_ABABA).date()
            latest = today + timedelta(days=offers.MADE_TO_ORDER_MAX_DAYS)
            if ready_by is None:
                raise ValidationFailed(
                    "ready_by_required", "Say on which day the order will be ready."
                )
            if not today <= ready_by <= latest:
                raise ValidationFailed(
                    "ready_by_invalid",
                    f"Choose a day from today to {offers.MADE_TO_ORDER_MAX_DAYS} days from now.",
                    details={"earliest": today.isoformat(), "latest": latest.isoformat()},
                )
            seller_order.ready_by = ready_by
            hold_until = made_to_order_hold_until(ready_by, hold_days)
        elif ready_by is not None:
            raise ValidationFailed(
                "ready_by_not_accepted", "A ready day is given only for an item made to order."
            )
        _move(
            db, seller_order, SellerOrderStatus.CONFIRMED, actor_type=ActorType.SELLER,
            actor_user_id=member.user_id, reason=None, now=now,
        )  # fmt: skip
        db.execute(
            update(InventoryReservation)
            .where(
                InventoryReservation.status == "held",
                InventoryReservation.order_item_id.in_(
                    select(OrderItem.id).where(OrderItem.seller_order_id == seller_order.id)
                ),
            )
            .values(expires_at=hold_until)
        )
        # A digital order (D-115): the buyer now pays the shop directly.
        _notify_buyer(
            db, seller_order, order,
            "order.digital_confirmed" if order.is_digital else "order.seller_confirmed",
        )  # fmt: skip
    else:
        if not reason:
            raise ValidationFailed("reason_required", "Say why you cannot fulfil this order.")
        _move(
            db, seller_order, SellerOrderStatus.DECLINED, actor_type=ActorType.SELLER,
            actor_user_id=member.user_id, reason=reason, now=now,
        )  # fmt: skip
        _release_everything(
            db,
            [seller_order.id],
            actor_type=ActorType.SELLER,
            actor_user_id=member.user_id,
            now=now,
        )
        _say_that_it_came_to_nothing(db, seller_order, order, "order.seller_declined")
        staff_events.note_order(db, StaffEventKind.ORDER_DECLINED, seller_order)
    return seller_order


def made_to_order_hold_until(ready_by: date, hold_days: int) -> datetime:
    """When a confirmed part made to order is overdue (D-114): the end of its
    ready day in Addis Ababa, plus the usual fulfilment days (D-043)."""
    return datetime.combine(ready_by + timedelta(days=1), time.min, ADDIS_ABABA) + timedelta(
        days=hold_days
    )


_BUYER_MAY_CANCEL_FROM = (SellerOrderStatus.PLACED, SellerOrderStatus.CONFIRMED)
# The buyer cancelled what the shop had accepted and not sent in the time that was promised: that is
# never held against the buyer (D-184).
CANCELLED_LATE = "cancelled_late"


def _refuse_if_paid(seller_order: SellerOrder, code: str) -> None:
    """A part with a recorded direct payment never ends undelivered without
    staff (D-086): the buyer's money would be left with no record of its way
    back. MarkX moves no money in Release 1, so nothing is refunded here; the
    order stays as it is and staff settle it with the shop. The database
    refuses the same end (`ck_seller_orders_paid_order_not_ended_undelivered`)."""
    if seller_order.paid_at is not None:
        raise Conflict(
            code,
            f"A payment is recorded for this order, so {BRAND} staff must settle the buyer's "
            f"money with the shop first. Please contact {BRAND} support.",
        )


def cancel_by_buyer(
    db: Session,
    user: User,
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    *,
    reason: str | None = None,
    now: datetime | None = None,
) -> SellerOrder:
    """The buyer cancels one seller's part of their own order, before it is
    packed, or once it is late (D-184). The stock goes back and the seller is told. Not once the seller
    has recorded a payment: that needs MarkX staff (D-086)."""
    order = db.scalar(select(Order).where(Order.id == order_id, Order.buyer_user_id == user.id))
    if order is None:
        # The same answer for another buyer's order and one that does not exist.
        raise NotFound("order_not_found", "That order was not found.")
    seller_order = db.scalar(
        select(SellerOrder)
        .where(SellerOrder.id == seller_order_id, SellerOrder.order_id == order.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    if seller_order is None:
        raise NotFound("order_not_found", "That order was not found.")
    # Read once this call holds the order (as in resolve_dispute), so its
    # event is never stamped before one that came first.
    now = now or _now()
    late = bool(last_days.late_ones(db, [seller_order], now))
    if seller_order.status not in _BUYER_MAY_CANCEL_FROM and not late:
        raise Conflict("order_cannot_be_cancelled", "This order can no longer be cancelled here.")
    _refuse_if_paid(seller_order, "order_paid_contact_support")
    _move(
        db, seller_order, SellerOrderStatus.CANCELLED, actor_type=ActorType.BUYER,
        actor_user_id=user.id, now=now,
        reason=CANCELLED_LATE if late else reason or "cancelled_by_buyer",
    )  # fmt: skip
    _release_everything(
        db, [seller_order.id], actor_type=ActorType.BUYER, actor_user_id=user.id, now=now
    )
    _notify_seller(db, seller_order, order, "order.cancelled_by_buyer")
    return seller_order


# A guest cancels only before the shop answers (F-28, the founder's decision
# of 25 November 2026; D-109): a shop that has accepted has set the goods
# aside, and one that declined or let the order expire has ended it. A
# signed-in buyer may cancel until the goods are packed
# (`_BUYER_MAY_CANCEL_FROM`). Either may cancel what the shop accepted and did
# not send in the time that was promised, also when it is packed
# (`last_days.late_ones`, D-184, PROVISIONAL P-184-3).
GUEST_MAY_CANCEL_FROM = (SellerOrderStatus.PLACED,)


def cancel_by_guest(
    db: Session,
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    *,
    expires: int,
    signature: str,
    now: datetime | None = None,
) -> Order:
    """A guest cancels one shop's part of their order from the tracking link,
    before the shop answers (F-28, D-109).

    The link is the guest's only key (C-07): a forged or expired one gets the
    same answer as an order that does not exist (`open_tracking_link`). A
    signed-in buyer's link never acts (D-048): they cancel from their own
    page. The stock held for the part goes back at once, in this
    transaction, and the shop is told in the same words as when a signed-in
    buyer cancels (the shop sees what it sees for a signed-in buyer, C-07).
    The part is locked as the shop's answer locks it, so whichever comes
    first wins."""
    order = open_tracking_link(db, order_id, expires=expires, signature=signature, now=now)
    refused = Conflict("order_cannot_be_cancelled", "This order can no longer be cancelled here.")
    if order.buyer_user_id is not None:
        raise refused
    seller_order = db.scalar(
        select(SellerOrder)
        .where(SellerOrder.id == seller_order_id, SellerOrder.order_id == order.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    if seller_order is None:
        raise NotFound("order_not_found", "That order was not found.")
    refuse_an_ended_link(db, order_id, signature)  # it may have ended while this call waited
    # Read once this call holds the part, as `cancel_by_buyer` does.
    now = now or _now()
    late = bool(last_days.late_ones(db, [seller_order], now))
    if seller_order.status not in GUEST_MAY_CANCEL_FROM and not late:
        raise refused
    _refuse_if_paid(seller_order, "order_paid_contact_support")
    _move(
        db, seller_order, SellerOrderStatus.CANCELLED, actor_type=ActorType.BUYER,
        actor_user_id=None, reason=CANCELLED_LATE if late else "cancelled_by_buyer", now=now,
    )  # fmt: skip
    _release_everything(
        db, [seller_order.id], actor_type=ActorType.BUYER, actor_user_id=None, now=now
    )
    _notify_seller(db, seller_order, order, "order.cancelled_by_buyer")
    return order


def expire_unanswered_orders(db: Session, *, now: datetime | None = None) -> int:
    """Scheduled job (`expire_stale`, G.7): a seller order nobody answered in
    time expires and its stock returns (P10: "a silent seller's order expires
    and releases its stock"). Returns how many expired.

    An order someone is acting on this instant is skipped; it is picked up on
    the next run if it is still unanswered.
    """
    now = now or _now()
    due = list(
        db.scalars(
            select(SellerOrder)
            .where(
                SellerOrder.status == SellerOrderStatus.PLACED,
                SellerOrder.response_deadline <= now,
            )
            .order_by(SellerOrder.id)
            .limit(EXPIRY_BATCH)
            .with_for_update(key_share=True, skip_locked=True)
        )
    )
    for seller_order in due:
        _move(
            db, seller_order, SellerOrderStatus.EXPIRED, actor_type=ActorType.SYSTEM,
            actor_user_id=None, reason="no_answer_in_time", now=now,
        )  # fmt: skip
    _release_everything(
        db, [so.id for so in due], actor_type=ActorType.SYSTEM, actor_user_id=None, now=now
    )
    for seller_order in due:
        order = _parent(db, seller_order)
        _say_that_it_came_to_nothing(db, seller_order, order, "order.seller_did_not_answer")
        _notify_seller(db, seller_order, order, "order.expired_unanswered")
        staff_events.note_order(db, StaffEventKind.ORDER_EXPIRED, seller_order)
    return len(due)


def give_time_to_answer_again(db: Session, *, now: datetime | None = None) -> int:
    """MarkX was away for a while, because its machine stood still or was lost: no shop could answer
    (D-201). Every order that waits has the whole time to answer again from now, by the hours of its
    shop, as if it had come this moment; one that has more than that keeps it. The hold on the
    stock goes on as long. Returns how many got more time."""
    now = now or _now()
    waiting = list(
        db.scalars(
            select(SellerOrder)
            .where(SellerOrder.status == SellerOrderStatus.PLACED)
            .order_by(SellerOrder.id)
            .with_for_update(key_share=True)
        )
    )
    window = settings_store.get_int(db, "orders.response_window_minutes")
    after_opening = settings_store.get_int(db, "orders.after_opening_minutes")
    longest, _ = opening.longest_wait(db)
    hours = opening.hours_of(db, {seller_order.seller_id for seller_order in waiting})
    longer = 0
    for seller_order in waiting:
        # Its absence does not count, as nowhere for an order that it has (D-184).
        shop = replace(hours[seller_order.seller_id], away_since=None, back_on=None)
        until = shop.answer_until(now, window, after_opening, longest)
        if until <= seller_order.response_deadline:
            continue
        seller_order.response_deadline = until
        db.execute(
            update(InventoryReservation)
            .where(
                InventoryReservation.status == ReservationStatus.HELD,
                InventoryReservation.order_item_id.in_(
                    select(OrderItem.id).where(OrderItem.seller_order_id == seller_order.id)
                ),
            )
            .values(expires_at=until)
        )
        # The shop is reminded before the new end as well.
        db.execute(
            delete(SellerOrderReminder).where(
                SellerOrderReminder.seller_order_id == seller_order.id,
                SellerOrderReminder.kind == ReminderKind.RESPONSE_DEADLINE.value,
            )
        )
        longer += 1
    db.flush()
    return longer


def remind_approaching_deadline(db: Session, *, now: datetime | None = None) -> int:
    """Scheduled job (D-092): remind a store's order handlers, once, that an
    order is still unanswered and its response deadline is close.

    Due: the seller order is still `placed`, its deadline is within
    `orders.response_reminder_minutes` and has not passed, and there was
    room for a reminder at all (the order is older than the lead time before
    its deadline). The order is locked as `expire_unanswered_orders` locks
    it, so an answer or the expiry that holds it is waited for or skipped,
    and its status is checked again under the lock: a confirmed, declined,
    cancelled or expired order is never reminded. The reminder row's primary
    key makes "once" a database rule, in the same transaction as the
    notifications. Returns how many orders were reminded.
    """
    now = now or _now()
    lead = timedelta(minutes=settings_store.get_int(db, "orders.response_reminder_minutes"))
    already = select(SellerOrderReminder.seller_order_id).where(
        SellerOrderReminder.seller_order_id == SellerOrder.id,
        SellerOrderReminder.kind == ReminderKind.RESPONSE_DEADLINE.value,
    )
    due = list(
        db.scalars(
            select(SellerOrder)
            .where(
                SellerOrder.status == SellerOrderStatus.PLACED,
                SellerOrder.response_deadline > now,
                SellerOrder.response_deadline <= now + lead,
                SellerOrder.created_at < SellerOrder.response_deadline - lead,
                ~already.exists(),
            )
            .order_by(SellerOrder.id)
            .limit(EXPIRY_BATCH)
            .with_for_update(key_share=True, skip_locked=True)
        )
    )
    reminded = 0
    hours = opening.hours_of(db, {seller_order.seller_id for seller_order in due})
    for seller_order in due:
        if seller_order.status != SellerOrderStatus.PLACED:
            continue  # answered between the read and the lock
        if not hours[seller_order.seller_id].is_open(now):
            continue  # nobody is there to read it (D-171): when it opens
        inserted = db.execute(
            insert(SellerOrderReminder)
            .values(
                seller_order_id=seller_order.id,
                kind=ReminderKind.RESPONSE_DEADLINE.value,
                sent_at=now,
            )
            .on_conflict_do_nothing()
            .returning(SellerOrderReminder.seller_order_id)
        ).scalar_one_or_none()
        if inserted is None:
            continue
        _notify_seller(
            db, seller_order, _parent(db, seller_order), "order.approaching_response_deadline"
        )
        staff_events.note_order(db, StaffEventKind.ORDER_UNANSWERED, seller_order)
        reminded += 1
    return reminded


# -- fulfilment: the second half of the life cycle (G.6, J.9, J.10) -----------------------


def handover_code(shipment: Shipment) -> str:
    """The buyer's one-time code (C-15). Derived, never stored (D-011): the
    buyer's page can show it again at any time, and a copy of the database
    reveals nothing. Raising `code_version` issues a new one."""
    return derive_numeric_code(HANDOVER_CODE_PURPOSE, str(shipment.id), str(shipment.code_version))


def _own_seller_order(
    db: Session, seller: Seller, member: SellerMember, seller_order_id: uuid.UUID
) -> SellerOrder:
    """This seller's own part of an order, locked, for a member who handles
    orders. Another seller's part looks exactly like one that does not exist."""
    if not seller_can(member.role, SellerCapability.HANDLE_ORDERS):
        raise PermissionDenied("permission_denied", "Your role in this store does not allow this.")
    return _lock_seller_order(db, seller_order_id, seller_id=seller.id)


def _lock_seller_order(
    db: Session, seller_order_id: uuid.UUID, *, seller_id: uuid.UUID | None = None
) -> SellerOrder:
    query = select(SellerOrder).where(SellerOrder.id == seller_order_id)
    if seller_id is not None:
        query = query.where(SellerOrder.seller_id == seller_id)
    seller_order = db.scalar(
        query.with_for_update(key_share=True).execution_options(populate_existing=True)
    )
    if seller_order is None:
        raise NotFound("order_not_found", "That order was not found.")
    return seller_order


def _refuse_staff_conflict(
    db: Session, actor: Actor, seller_order: SellerOrder, action: str
) -> None:
    """D-098: staff never act on a seller order of a store they belong to, nor
    on an order they placed themselves."""
    buyer_user_id = db.scalar(select(Order.buyer_user_id).where(Order.id == seller_order.order_id))
    conflict.refuse_conflict(
        db, actor, action=action, target_type="seller_order", target_id=seller_order.id,
        seller_ids=[seller_order.seller_id], buyer_user_id=buyer_user_id,
    )  # fmt: skip


def _shipment(db: Session, seller_order: SellerOrder) -> Shipment:
    """The seller order's one shipment, locked after the seller order (the
    tracking events point at it, so never a plain FOR UPDATE: D-027)."""
    shipment = db.scalar(
        select(Shipment)
        .where(Shipment.seller_order_id == seller_order.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    assert shipment is not None, "a seller order is always created with its shipment"
    return shipment


def _track(
    db: Session,
    shipment: Shipment,
    status: ShipmentStatus,
    *,
    actor_type: ActorType,
    actor_user_id: uuid.UUID | None,
    note: str | None = None,
) -> None:
    """Every change to a shipment writes its tracking event (J.10). A link that the rider has
    works while the parcel is on its way, and ends here with it (D-161). The history keeps with
    whom it went out each time (D-164)."""
    shipment.status = status.value
    goes_out = status == ShipmentStatus.OUT_FOR_DELIVERY
    if not goes_out:
        rider_links.end(db, shipment.id, "over", now=_now())
    db.add(
        TrackingEvent(
            shipment_id=shipment.id,
            status=status.value,
            note=note,
            source=actor_type.value,
            actor_user_id=actor_user_id,
            rider_name=shipment.rider_name if goes_out else None,
            rider_phone=shipment.rider_phone if goes_out else None,
            courier_name=shipment.courier_name if goes_out else None,
            courier_phone=shipment.courier_phone if goes_out else None,
            arrives_on=shipment.arrives_on if goes_out else None,
            occurred_at=func.clock_timestamp(),
        )
    )
    db.flush()


def mark_ready(
    db: Session,
    seller: Seller,
    member: SellerMember,
    seller_order_id: uuid.UUID,
    *,
    now: datetime | None = None,
) -> SellerOrder:
    """The order is packed (`confirmed -> ready`). A rider or collection order
    now carries a live handover code; a partner-courier job would appear on
    the staff dispatch board (P11, not built), so for now the seller dispatches."""
    now = now or _now()
    seller_order = _own_seller_order(db, seller, member, seller_order_id)
    if _parent(db, seller_order).is_digital:
        raise Conflict(
            "digital_released_by_payment",
            "A digital order is released when you record the buyer's payment.",
        )
    _move(
        db, seller_order, SellerOrderStatus.READY, actor_type=ActorType.SELLER,
        actor_user_id=member.user_id, reason=None, now=now,
    )  # fmt: skip
    seller_order.ready_at = now
    shipment = _shipment(db, seller_order)
    _track(db, shipment, ShipmentStatus.READY, actor_type=ActorType.SELLER, actor_user_id=member.user_id)  # fmt: skip
    order = _parent(db, seller_order)
    template = (
        "order.ready_for_collection"
        if shipment.mode == DeliveryMode.SHOP_COLLECTION
        else "order.ready"
    )
    end = last_days.last_days_of(db, [seller_order]).get(seller_order.id)
    said = {"last_day": end.isoformat()} if end and template.endswith("collection") else {}
    _notify_buyer(db, seller_order, order, template, **said)
    return seller_order


@dataclass(frozen=True, slots=True)
class GoesWith:
    """With whom goods leave the shop: its rider; or, to another town or by bus, who carries them,
    the number to call and the day on which they should arrive (D-180)."""

    rider_name: str | None = None
    rider_phone: str | None = None
    courier_name: str | None = None
    courier_phone: str | None = None
    arrives_on: date | None = None


def says_who_and_when(shipment: Shipment) -> bool:
    """Whether the shop has to write with whom it goes, a number and the day: goods for another
    town, and goods that no rider brings to the door."""
    return shipment.to_other_town or shipment.mode == DeliveryMode.TRANSPORT


def _write_down_the_way(shipment: Shipment, goes: GoesWith, now: datetime) -> None:
    """Whoever goes this time, and nobody of an earlier try: a rider's link is sent to this number
    (D-163)."""
    by_transport = shipment.mode == DeliveryMode.TRANSPORT
    name = (goes.courier_name if by_transport else goes.rider_name) or ""
    phone = (goes.courier_phone if by_transport else goes.rider_phone) or ""
    if says_who_and_when(shipment):
        missing = [
            field
            for field, value in (
                ("with_whom", name.strip()), ("phone", phone.strip()), ("arrives_on", goes.arrives_on)
            )
            if not value
        ]  # fmt: skip
        if missing:
            raise ValidationFailed(
                "way_details_missing",
                "Write with whom the goods go, a number to call and the day on which they arrive.",
                details={"missing": missing},
            )
        today = now.astimezone(ADDIS_ABABA).date()
        latest = today + timedelta(days=MOST_DAYS)
        assert goes.arrives_on is not None
        if not today <= goes.arrives_on <= latest:
            raise ValidationFailed(
                "arrives_on_invalid",
                f"Choose a day from today to {MOST_DAYS} days from now.",
                details={"earliest": today.isoformat(), "latest": latest.isoformat()},
            )
        shipment.arrives_on = goes.arrives_on
    else:
        shipment.arrives_on = None
    if by_transport:
        shipment.rider_name = shipment.rider_phone = None
        shipment.courier_name = " ".join(name.split())
        number = " ".join(phone.replace("-", " ").split())
        if not re.match(COURIER_PHONE, number):
            raise ValidationFailed("courier_phone_invalid", "Write a phone number to call.")
        shipment.courier_phone = number
        return
    shipment.courier_name = shipment.courier_phone = None
    shipment.rider_name = goes.rider_name
    try:
        shipment.rider_phone = (
            normalize_phone(goes.rider_phone) if goes.rider_phone is not None else None
        )
    except InvalidPhoneNumber as exc:
        raise ValidationFailed("phone_invalid", "Enter an Ethiopian mobile number.") from exc


def _dispatch(
    db: Session,
    seller_order: SellerOrder,
    *,
    actor_type: ActorType,
    actor_user_id: uuid.UUID | None,
    goes: GoesWith,
    now: datetime,
) -> SellerOrder:
    """`ready -> out_for_delivery`, or a retry after a failed handover. The rider's link for
    this way is made with it (S-15, D-161); a bus gets none (D-180)."""
    shipment = _shipment(db, seller_order)
    if shipment.mode == DeliveryMode.SHOP_COLLECTION:
        raise Conflict(
            "collection_order",
            "The buyer collects this order at the shop: enter their handover code instead.",
        )
    _move(
        db, seller_order, SellerOrderStatus.OUT_FOR_DELIVERY, actor_type=actor_type,
        actor_user_id=actor_user_id, reason=None, now=now,
    )  # fmt: skip
    if shipment.dispatched_at is None:
        shipment.dispatched_at = now
    _write_down_the_way(shipment, goes, now)
    shipment.failure_reason = None
    _track(db, shipment, ShipmentStatus.OUT_FOR_DELIVERY, actor_type=actor_type, actor_user_id=actor_user_id)  # fmt: skip
    if shipment.mode != DeliveryMode.TRANSPORT:
        rider_links.make(
            db, shipment, made_by="staff" if actor_type == ActorType.STAFF else "seller",
            made_by_user_id=actor_user_id, now=now,
        )  # fmt: skip
    order = _parent(db, seller_order)
    if not says_who_and_when(shipment):
        _notify_buyer(db, seller_order, order, "order.out_for_delivery")
        return seller_order
    # The day stands in the message; with whom it goes and the number, on the order's page.
    assert shipment.arrives_on is not None
    _notify_buyer(
        db, seller_order, order,
        "order.sent_by_transport"
        if shipment.mode == DeliveryMode.TRANSPORT
        else "order.sent_to_another_town",
        arrives_on=shipment.arrives_on.isoformat(),
    )  # fmt: skip
    return seller_order


def seller_dispatch(
    db: Session,
    seller: Seller,
    member: SellerMember,
    seller_order_id: uuid.UUID,
    *,
    goes: GoesWith = GoesWith(),
    same_rider: bool = False,
    now: datetime | None = None,
) -> SellerOrder:
    """The goods leave the shop (S-12). `same_rider`: whoever it went out with
    the last time, for the bot, which shows no names (D-164)."""
    seller_order = _own_seller_order(db, seller, member, seller_order_id)
    if same_rider:
        parcel = _shipment(db, seller_order)
        goes = GoesWith(rider_name=parcel.rider_name, rider_phone=parcel.rider_phone)
    return _dispatch(
        db, seller_order, actor_type=ActorType.SELLER, actor_user_id=member.user_id, goes=goes,
        now=now or _now(),
    )  # fmt: skip


def staff_dispatch(
    db: Session,
    actor: Actor,
    seller_order_id: uuid.UUID,
    *,
    goes: GoesWith = GoesWith(),
    now: datetime | None = None,
) -> SellerOrder:
    """Staff send a parcel out, for a partner courier (J.9) or on a seller's
    behalf. Audit-logged; the event names the role, never the person."""
    seller_order = _lock_seller_order(db, seller_order_id)
    _refuse_staff_conflict(db, actor, seller_order, "seller_order.dispatch")
    _dispatch(
        db, seller_order, actor_type=ActorType.STAFF, actor_user_id=actor.user_id, goes=goes,
        now=now or _now(),
    )  # fmt: skip
    audit.record_by(
        db, actor, "seller_order.dispatch", "seller_order", seller_order.id,
        after={"rider_name": goes.rider_name or goes.courier_name},
    )  # fmt: skip
    return seller_order


def confirm_delivery(
    db: Session,
    seller_order: SellerOrder,
    *,
    code: str,
    actor_type: ActorType,
    actor_user_id: uuid.UUID | None,
    now: datetime,
) -> SellerOrder:
    """The buyer gives the code and the goods change hands (G.7, C-15).

    The code is compared in constant time against the derived value. A wrong
    code counts, and the count is kept even though the request fails, as for
    login codes; after `MAX_HANDOVER_ATTEMPTS` nothing is accepted until
    staff issue a new code. A right code marks `delivered` and starts the
    problem window.
    """
    if seller_order.status not in (SellerOrderStatus.READY, SellerOrderStatus.OUT_FOR_DELIVERY):
        raise Conflict("order_not_awaiting_handover", "This order is not waiting for a handover.")
    shipment = _shipment(db, seller_order)
    if (
        seller_order.status == SellerOrderStatus.READY
        and shipment.mode != DeliveryMode.SHOP_COLLECTION
    ):
        raise Conflict("order_not_dispatched", "Dispatch the order before entering the code.")
    if shipment.handover_attempts >= MAX_HANDOVER_ATTEMPTS:
        raise Conflict(
            "handover_code_locked",
            f"Too many wrong codes. Ask {BRAND} to issue the buyer a new code.",
        )
    if not constant_time_equal(code.strip(), handover_code(shipment)):
        shipment.handover_attempts += 1
        attempts_left = MAX_HANDOVER_ATTEMPTS - shipment.handover_attempts
        # The wrong attempt must be remembered even though this request fails.
        db.commit()
        if attempts_left <= 0:
            raise Conflict(
                "handover_code_locked",
                f"Too many wrong codes. Ask {BRAND} to issue the buyer a new code.",
                details={"attempts_left": 0},
            )
        raise Conflict(
            "handover_code_wrong",
            "That is not the buyer's code.",
            details={"attempts_left": attempts_left},
        )
    _move(
        db, seller_order, SellerOrderStatus.DELIVERED, actor_type=actor_type,
        actor_user_id=actor_user_id, reason=None, now=now,
    )  # fmt: skip
    seller_order.delivered_at = now
    seller_order.problem_window_ends_at = now + timedelta(
        hours=settings_store.get_int(db, "orders.problem_window_hours")
    )
    shipment.delivered_at = now
    _track(db, shipment, ShipmentStatus.DELIVERED, actor_type=actor_type, actor_user_id=actor_user_id)  # fmt: skip
    _notify_buyer(db, seller_order, _parent(db, seller_order), "order.delivered")
    return seller_order


def seller_confirm_delivery(
    db: Session,
    seller: Seller,
    member: SellerMember,
    seller_order_id: uuid.UUID,
    *,
    code: str,
    now: datetime | None = None,
) -> SellerOrder:
    """The seller, or its rider through the seller's account, enters the
    buyer's code at the door or at the counter."""
    seller_order = _own_seller_order(db, seller, member, seller_order_id)
    return confirm_delivery(
        db, seller_order, code=code, actor_type=ActorType.SELLER, actor_user_id=member.user_id,
        now=now or _now(),
    )  # fmt: skip


def report_delivery_failed(
    db: Session,
    seller: Seller,
    member: SellerMember,
    seller_order_id: uuid.UUID,
    *,
    reason: str,
    now: datetime | None = None,
) -> SellerOrder:
    """The handover did not happen (`out_for_delivery -> delivery_failed`).
    The reason is recorded; a retry dispatches again."""
    seller_order = _own_seller_order(db, seller, member, seller_order_id)
    return delivery_failed(
        db, seller_order, reason=reason, actor_type=ActorType.SELLER,
        actor_user_id=member.user_id, now=now or _now(),
    )  # fmt: skip


def delivery_failed(
    db: Session,
    seller_order: SellerOrder,
    *,
    reason: str,
    actor_type: ActorType,
    actor_user_id: uuid.UUID | None,
    now: datetime,
) -> SellerOrder:
    """The same whether the shop says it or the rider (D-161). The caller holds the seller
    order's lock."""
    _move(
        db, seller_order, SellerOrderStatus.DELIVERY_FAILED, actor_type=actor_type,
        actor_user_id=actor_user_id, reason=reason, now=now,
    )  # fmt: skip
    shipment = _shipment(db, seller_order)
    shipment.failure_reason = reason
    _track(
        db, shipment, ShipmentStatus.DELIVERY_FAILED, actor_type=actor_type,
        actor_user_id=actor_user_id, note=reason,
    )  # fmt: skip
    # The message also asks whether they got it after all (D-134).
    by_rider = actor_type == ActorType.RIDER
    received.ask(db, seller_order, ReceivedCause.FAILED, now=now, by_rider=by_rider)
    # The buyer reads who said so (D-164).
    template = "order.delivery_failed_by_rider" if by_rider else "order.delivery_failed"
    _notify_buyer(db, seller_order, _parent(db, seller_order), template)
    staff_events.note_order(db, StaffEventKind.ORDER_FAILED, seller_order)
    return seller_order


def return_to_seller(
    db: Session,
    seller: Seller,
    member: SellerMember,
    seller_order_id: uuid.UUID,
    *,
    reason: str,
    now: datetime | None = None,
) -> SellerOrder:
    """The goods go back to the shelf (`delivery_failed -> returned`): the
    held stock is released and the pending payment intent cancelled. Not once
    a payment is recorded: the buyer's money needs MarkX staff (D-086)."""
    now = now or _now()
    seller_order = _own_seller_order(db, seller, member, seller_order_id)
    _refuse_if_paid(seller_order, "paid_order_needs_staff")
    _move(
        db, seller_order, SellerOrderStatus.RETURNED, actor_type=ActorType.SELLER,
        actor_user_id=member.user_id, reason=reason, now=now,
    )  # fmt: skip
    _release_everything(
        db, [seller_order.id], actor_type=ActorType.SELLER, actor_user_id=member.user_id, now=now
    )
    shipment = _shipment(db, seller_order)
    _track(
        db, shipment, ShipmentStatus.RETURNED, actor_type=ActorType.SELLER,
        actor_user_id=member.user_id, note=reason,
    )  # fmt: skip
    received.ask(db, seller_order, ReceivedCause.RETURNED, now=now)
    _notify_buyer(db, seller_order, _parent(db, seller_order), "order.returned")
    return seller_order


def _commit_held_stock(
    db: Session, seller_order: SellerOrder, *, actor_user_id: uuid.UUID | None, now: datetime
) -> None:
    """The goods are gone from the shop for good: every unit held for this
    seller order leaves `on_hand`, in ascending offer id order. The caller
    holds the seller order's lock. The only caller of `commit_stock`."""
    held = list(
        db.scalars(
            select(InventoryReservation)
            .join(OrderItem, OrderItem.id == InventoryReservation.order_item_id)
            .where(
                OrderItem.seller_order_id == seller_order.id,
                InventoryReservation.status == ReservationStatus.HELD,
            )
            .order_by(InventoryReservation.offer_id, InventoryReservation.id)
            .with_for_update(of=InventoryReservation)
        )
    )
    for reservation in held:
        offers.commit_stock(
            db, reservation.offer_id, reservation.quantity, reference_type="order_item",
            reference_id=reservation.order_item_id, actor_user_id=actor_user_id,
        )  # fmt: skip
        reservation.status = ReservationStatus.COMMITTED.value
        reservation.closed_at = now


def complete_seller_order(
    db: Session,
    seller_order: SellerOrder,
    *,
    actor_type: ActorType,
    actor_user_id: uuid.UUID | None,
    now: datetime,
    given_back_santim: int = 0,
    quiet: bool = False,
) -> SellerOrder:
    """`delivered -> completed` (G.7): the stock leaves the shop and the fee
    is charged. `given_back_santim`: the part of the money that ended a problem (D-176). `quiet`: the
    caller tells both sides itself.

    The caller holds the seller order's lock. Each held reservation is
    committed in ascending offer id order through `commit_stock`, the only
    code that lowers `on_hand`; then the fee is computed from the rate copied
    onto each line at placement (D-042), on item value only (J.8), written to
    `fee_charges` and, when above zero, posted to the ledger (G.10 rule 4).
    A founding shop's sale that completes in its free months costs nothing,
    and its charge names the founding rule (D-117).
    """
    _move(
        db, seller_order, SellerOrderStatus.COMPLETED, actor_type=actor_type,
        actor_user_id=actor_user_id, reason=None, now=now,
    )  # fmt: skip
    seller_order.completed_at = now
    seller_order.given_back_santim = given_back_santim
    _commit_held_stock(db, seller_order, actor_user_id=actor_user_id, now=now)
    charge_fee_for(db, seller_order, now=now)
    if quiet:
        return seller_order
    order = _parent(db, seller_order)
    _notify_buyer(db, seller_order, order, "order.completed")
    _notify_seller(db, seller_order, order, "order.completed_for_seller")
    return seller_order


def fee_as_ordered(db: Session, seller_order: SellerOrder, items: list[OrderItem]) -> Fee:
    """The fee of a part by the rate and the ceiling that its lines got when they were ordered, on what
    the shop keeps of their price (D-176)."""
    # Each rule's cap per order applies here (D-099): no fee exceeds it.
    return seller_order_fee(fee_lines(items, _given_back_of(db, seller_order, items)))


def charge_fee_for(db: Session, seller_order: SellerOrder, *, now: datetime) -> None:
    """MarkX's fee on a sale that stands: one that completes, or one that staff
    find was delivered although the shop had said otherwise (D-134). Once for
    each part (the database refuses a second). When the shop gave a part of the
    money back, the fee is on what it keeps of the price of the goods (D-176).
    The caller holds the seller order's lock."""
    items = list(
        db.scalars(
            select(OrderItem)
            .where(OrderItem.seller_order_id == seller_order.id)
            .order_by(OrderItem.id)
        )
    )
    computed = fee_as_ordered(db, seller_order, items)
    # D-117 (F-34): completed in its shop's free founding months, the sale
    # costs nothing; completed later, it pays the rate copied at placement.
    free = founding.free_rule_at(db, seller_order.seller_id, now)
    fee = Money(0) if free is not None else computed.amount
    seller_order.commission_santim = fee.amount
    order = _parent(db, seller_order)
    charge = FeeCharge(
        seller_order_id=seller_order.id,
        item_value_santim=seller_order.items_total_santim - seller_order.given_back_santim,
        amount_santim=fee.amount,
        cap_applied=computed.cap_applied and free is None,
        free_rule_id=free.id if free is not None else None,
    )
    if fee.amount > 0:
        charge.ledger_transaction_id = ledger.charge_fee(
            db, seller_id=seller_order.seller_id, seller_order_id=seller_order.id, fee=fee,
            order_code=order.code,
        ).id  # fmt: skip
    db.add(charge)
    db.flush()


def _given_back_of(
    db: Session, seller_order: SellerOrder, items: Sequence[OrderItem]
) -> dict[uuid.UUID, int]:
    """Off which lines comes what was given back (PROVISIONAL P-176-5): the lines that were wrong
    first, each up to its price, and then the others. It matters where the lines pay different
    rates."""
    left = seller_order.given_back_santim
    if not left:
        return {}
    wrong = set(
        db.scalars(
            select(DisputeItem.order_item_id)
            .join(DisputeCase, DisputeCase.id == DisputeItem.case_id)
            .where(DisputeCase.seller_order_id == seller_order.id)
        )
    )
    less: dict[uuid.UUID, int] = {}
    for item in sorted(items, key=lambda one: (one.id not in wrong, one.id)):
        less[item.id] = min(left, item.line_total_santim)
        left -= less[item.id]
    return less


def confirm_received(
    db: Session,
    user: User,
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    *,
    now: datetime | None = None,
) -> SellerOrder:
    """The buyer says the goods are right: the part completes at once instead
    of when the problem window closes (G.6)."""
    order = db.scalar(select(Order).where(Order.id == order_id, Order.buyer_user_id == user.id))
    if order is None:
        raise NotFound("order_not_found", "That order was not found.")
    seller_order = db.scalar(
        select(SellerOrder)
        .where(SellerOrder.id == seller_order_id, SellerOrder.order_id == order.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    if seller_order is None:
        raise NotFound("order_not_found", "That order was not found.")
    if seller_order.status != SellerOrderStatus.DELIVERED:
        raise Conflict("order_not_delivered", "Only a delivered order can be confirmed received.")
    # Read once this call holds the order (as in resolve_dispute), so its
    # event is never stamped before one that came first.
    now = now or _now()
    return complete_seller_order(
        db, seller_order, actor_type=ActorType.BUYER, actor_user_id=user.id, now=now
    )


def complete_after_problem_window(db: Session, *, now: datetime | None = None) -> int:
    """Scheduled job: a delivered seller order whose problem window passed
    without a report completes (G.6: "the window passed"). Returns how many.

    Each order completes in its own savepoint (D-060), so one that fails (a
    bug, a stock row out of line, a deadlock) is undone alone, stays
    `delivered`, is logged with its id and is tried again on the next run,
    while every other due order completes. The database's commit-time checks
    (the balanced ledger, the event for every status change) are made to run
    inside the savepoint too (`SET CONSTRAINTS ALL IMMEDIATE`), because a
    violation found only at the job's commit would undo every order at once.
    """
    now = now or _now()
    due = list(
        db.scalars(
            select(SellerOrder)
            .where(
                SellerOrder.status == SellerOrderStatus.DELIVERED,
                SellerOrder.problem_window_ends_at <= now,
            )
            .order_by(SellerOrder.id)
            .limit(EXPIRY_BATCH)
            .with_for_update(key_share=True, skip_locked=True)
        )
    )
    completed = 0
    # What an earlier one locked stays locked until the end: so all of them at once, in the one order.
    hold_counts(db, [one.id for one in due])
    for seller_order in due:
        seller_order_id = seller_order.id
        try:
            with db.begin_nested():
                complete_seller_order(
                    db, seller_order, actor_type=ActorType.SYSTEM, actor_user_id=None, now=now
                )
                # Every check that is deferred to commit runs here instead,
                # while this order's work can still be undone alone.
                db.execute(text("set constraints all immediate"))
        except Exception:
            logger.exception(
                "a seller order could not complete; it stays delivered and is tried again",
                extra={
                    "seller_order_id": str(seller_order_id),
                    "job": "complete_after_problem_window",
                },
            )
        else:
            completed += 1
        finally:
            # All four deferrable checks are declared INITIALLY DEFERRED.
            db.execute(text("set constraints all deferred"))
    return completed


def cancel_overdue_fulfilment(db: Session, *, now: datetime | None = None) -> int:
    """Scheduled job (D-043): a confirmed or ready seller order whose
    fulfilment hold on the stock has expired is cancelled and its stock
    returns. A parcel already on the road is never touched here, nor a part
    with a recorded payment (D-086). A part made to order (D-114), which
    holds no stock, is overdue at the same moment: the end of its ready day
    plus the fulfilment days (`made_to_order_hold_until`)."""
    now = now or _now()
    hold_days = settings_store.get_int(db, "orders.fulfilment_hold_days")
    # made_to_order_hold_until(ready_by) <= now, as a date comparison.
    last_ready_day = now.astimezone(ADDIS_ABABA).date() - timedelta(days=hold_days + 1)
    # A digital part (D-115) holds no stock either: the shop accepted it and
    # no payment was recorded within the fulfilment days (PROVISIONAL P-115-5).
    digital_unpaid = SellerOrder.order_id.in_(select(Order.id).where(Order.is_digital)) & (
        SellerOrder.confirmed_at <= now - timedelta(days=hold_days)
    )
    overdue = (
        select(OrderItem.seller_order_id)
        .join(InventoryReservation, InventoryReservation.order_item_id == OrderItem.id)
        .where(
            InventoryReservation.status == ReservationStatus.HELD,
            InventoryReservation.expires_at <= now,
        )
    )
    due = list(
        db.scalars(
            select(SellerOrder)
            .where(
                SellerOrder.status.in_((SellerOrderStatus.CONFIRMED, SellerOrderStatus.READY)),
                or_(
                    SellerOrder.id.in_(overdue),
                    SellerOrder.ready_by <= last_ready_day,
                    digital_unpaid,
                ),
                # A part the buyer has paid for is never cancelled by a job:
                # it keeps its stock and the operations watch asks staff to
                # settle it (D-086, `paid_orders_waiting`).
                SellerOrder.paid_at.is_(None),
                # Nor one whose buyer says it is paid (D-132).
                ~paying.claimed(),
            )
            .order_by(SellerOrder.id)
            .limit(EXPIRY_BATCH)
            .with_for_update(key_share=True, skip_locked=True)
        )
    )
    # Asked again now that the rows are held: "I have paid" may have come in
    # between, and it is written under the same lock.
    said_paid = paying.claims_of(db, [so.id for so in due])
    due = [so for so in due if so.id not in said_paid]
    for seller_order in due:
        _move(
            db, seller_order, SellerOrderStatus.CANCELLED, actor_type=ActorType.SYSTEM,
            actor_user_id=None, reason="fulfilment_hold_expired", now=now,
        )  # fmt: skip
    _release_everything(
        db, [so.id for so in due], actor_type=ActorType.SYSTEM, actor_user_id=None, now=now
    )
    for seller_order in due:
        order = _parent(db, seller_order)
        if order.is_digital:
            # Nobody ever said that it was paid, and a file or a key goes out only with the shop's
            # word that it was: there is nothing to ask about (D-206). Once the buyer said "I have
            # paid", this job never comes here.
            _notify_buyer(db, seller_order, order, "order.digital_ended_nobody_paid")
        else:
            received.ask(db, seller_order, ReceivedCause.NOT_MARKED, now=now)
            _notify_buyer(db, seller_order, order, "order.cancelled_not_fulfilled")
        _notify_seller(db, seller_order, order, "order.cancelled_not_fulfilled_for_seller")
    return len(due)


def remind_of_the_last_days(db: Session, now: datetime) -> int:
    """Scheduled job (D-184): `last_days` says what of, and this tells both sides."""

    def buyer(part: SellerOrder, template: str, said: dict[str, str]) -> None:
        _notify_buyer(db, part, _parent(db, part), template, **said)

    def shop(part: SellerOrder, template: str, said: dict[str, str]) -> None:
        _notify_seller(db, part, _parent(db, part), template, **said)

    return last_days.remind(db, now, buyer=buyer, shop=shop)


def ask_about_the_road(db: Session, *, now: datetime | None = None) -> int:
    """The job: a part that the shop sent out and never spoke of again never ends
    by itself, because nobody knows where the goods are (D-099). Once its time on
    the road is over its buyer is asked whether they got it (D-134)."""
    now = now or _now()
    asked, event = aliased(ReceivedQuestion), aliased(OrderStatusEvent)
    due = list(
        db.scalars(
            select(SellerOrder)
            .where(
                stalled.stalled_on_the_road(db, now),
                ~exists().where(
                    asked.seller_order_id == SellerOrder.id,
                    asked.asked_at
                    >= select(func.max(event.occurred_at))
                    .where(
                        event.seller_order_id == SellerOrder.id,
                        event.to_status == SellerOrderStatus.OUT_FOR_DELIVERY,
                    )
                    # This part's own, and not the last one that went out of all (D-170).
                    .correlate(SellerOrder)
                    .scalar_subquery(),
                ),
                # A "yes" that waits for staff is not asked again.
                ~received.waiting_for_staff(),
            )
            .order_by(SellerOrder.id)
            .limit(EXPIRY_BATCH)
            .with_for_update(key_share=True, skip_locked=True, of=SellerOrder)
        )
    )
    for seller_order in due:
        received.ask(db, seller_order, ReceivedCause.ON_THE_ROAD, now=now)
        _notify_buyer(db, seller_order, _parent(db, seller_order), "order.did_you_get_it")
    return len(due)


def record_direct_payment(
    db: Session,
    seller: Seller,
    member: SellerMember,
    actor: Actor,
    seller_order_id: uuid.UUID,
    *,
    method: str,
    digital_keys: Mapping[uuid.UUID, str] | None = None,
    now: datetime | None = None,
) -> SellerOrder:
    """The seller says the buyer paid them directly (D.12, Release 1), once
    the goods are handed over (`PAYABLE`; F-09, D-087): never in advance.

    Recorded as the seller's word, with the method and the server's time; the
    status does not move (`paid` belongs to Protected prepay). Never from a
    browser redirect: this is a signed-in member's deliberate action, and it
    is audit-logged.

    A digital order (D-115) is the one exception the founder made to "from
    the handover on": the buyer pays the shop once it accepts, and recording
    that payment is what releases the item (`_record_digital_payment`), in the same
    transaction. So a digital part is paid at `confirmed`, and leaves this
    call `delivered` and paid; a licence key is typed here, one per key line
    (`digital_keys`, by order line). Nothing is ever paid but not released.
    """
    seller_order = _own_seller_order(db, seller, member, seller_order_id)
    # Read once this call holds the order (as in resolve_dispute), so its
    # event is never stamped before one that came first.
    now = now or _now()
    order = _parent(db, seller_order)
    if order.is_digital:
        return _record_digital_payment(
            db, seller_order, order, member, actor, method=method,
            digital_keys=digital_keys or {}, now=now,
        )  # fmt: skip
    if digital_keys:
        raise ValidationFailed(
            "digital_key_not_accepted", "A licence key is given only for a digital order."
        )
    if seller_order.status not in PAYABLE:
        raise Conflict(
            "payment_not_recordable",
            "A payment can be recorded only once the goods are handed over, and never on an "
            "order that ended without them.",
        )
    if seller_order.paid_at is not None:
        raise Conflict("already_paid", "A payment was already recorded for this order.")
    if method == "cash" and _shipment(db, seller_order).mode == DeliveryMode.TRANSPORT:
        # Nobody took money where it arrived (D-180, D-187).
        raise ValidationFailed(
            "cash_not_by_transport",
            "What went by bus or another transport is not paid in cash. Choose how the buyer paid "
            "you: Telebirr, bank transfer or EthQR.",
        )
    intent = db.scalar(
        select(PaymentIntent)
        .where(PaymentIntent.seller_order_id == seller_order.id)
        .with_for_update(key_share=True)
    )
    assert intent is not None, "a seller order is always created with its payment intent"
    seller_order.paid_method = method
    seller_order.paid_at = now
    intent.status = IntentStatus.SUCCEEDED.value
    intent.method = method
    intent.settled_at = now
    db.add(
        PaymentAttempt(
            intent_id=intent.id,
            status="succeeded",
            raw_result={"recorded_by": "seller", "method": method},
            recorded_by_user_id=member.user_id,
        )
    )
    db.flush()
    audit.record_by(
        db, actor, "seller_order.record_payment", "seller_order", seller_order.id,
        after={"method": method, "amount_santim": intent.amount_santim},
    )  # fmt: skip
    _notify_buyer(db, seller_order, _parent(db, seller_order), "order.payment_recorded")
    staff_events.note_order(db, StaffEventKind.ORDER_DONE, seller_order)
    return seller_order


DIGITAL_KEY_MAX_CHARS = 500
_NOT_ONE_PLAIN_LINE = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


def checked_key(item_id: uuid.UUID, typed: str | None) -> str:
    """A licence key or code as the shop typed it: one plain line."""
    key = (typed or "").strip()
    if not key or len(key) > DIGITAL_KEY_MAX_CHARS or _NOT_ONE_PLAIN_LINE.search(key):
        raise ValidationFailed(
            "digital_key_required",
            f"Type the buyer's licence key or code: one line, up to {DIGITAL_KEY_MAX_CHARS} "
            "characters.",
            details={"order_item_id": str(item_id)},
        )
    return key


def _record_digital_payment(
    db: Session,
    seller_order: SellerOrder,
    order: Order,
    member: SellerMember,
    actor: Actor,
    *,
    method: str,
    digital_keys: Mapping[uuid.UUID, str],
    now: datetime,
) -> SellerOrder:
    """A digital part's payment, recorded, and its items released at once
    (D-115; the founder's request of 3 December 2026, part 3): the buyer
    orders, the shop accepts, the buyer pays the shop directly, the shop
    records it here, and MarkX releases the file, link or key on the
    buyer's order page and in Telegram. Everything is checked before
    anything changes; then, in one transaction, the part moves `confirmed ->
    ready -> delivered` (the release is its handover, so the database's rule
    that a payment is recorded only from the handover on still holds), each
    line keeps what it released, and the payment is written. The problem
    window starts as for any delivery."""
    if seller_order.paid_at is not None:
        raise Conflict("already_paid", "A payment was already recorded for this order.")
    if seller_order.status != SellerOrderStatus.CONFIRMED:
        raise Conflict(
            "payment_not_recordable",
            "Record the payment for a digital order once you have accepted it and the buyer has "
            "paid you, never on an order that ended or was already released.",
        )
    if method not in DIGITAL_PAYMENT_METHODS:
        raise ValidationFailed(
            "digital_payment_method",
            "A digital item is paid by Telebirr, bank transfer or EthQR.",
            details={"methods": list(DIGITAL_PAYMENT_METHODS)},
        )
    items = list(
        db.scalars(
            select(OrderItem)
            .where(OrderItem.seller_order_id == seller_order.id)
            .order_by(OrderItem.id)
        )
    )
    key_lines = {item.id for item in items if item.digital_delivery == DigitalDelivery.KEY}
    unknown = sorted(str(item_id) for item_id in set(digital_keys) - key_lines)
    if unknown:
        raise ValidationFailed(
            "digital_key_not_accepted",
            "A licence key is given only for a line that sells one.",
            details={"order_item_ids": unknown},
        )
    keys: dict[uuid.UUID, str] = {}
    for item_id in key_lines:
        keys[item_id] = checked_key(item_id, digital_keys.get(item_id))
    assets = {}
    for item in items:
        if item.digital_delivery in (DigitalDelivery.FILE, DigitalDelivery.LINK):
            asset = digital_items.current_asset(db, item.offer_id)
            if asset is None:
                raise Conflict(
                    "digital_file_missing",
                    "Add the file or link this listing sells before you record the payment.",
                )
            assets[item.id] = asset
    intent = db.scalar(
        select(PaymentIntent)
        .where(PaymentIntent.seller_order_id == seller_order.id)
        .with_for_update(key_share=True)
    )
    assert intent is not None, "a seller order is always created with its payment intent"

    # The release: the part's handover, with no code (nothing is carried).
    shipment = _shipment(db, seller_order)
    _move(
        db, seller_order, SellerOrderStatus.READY, actor_type=ActorType.SELLER,
        actor_user_id=member.user_id, reason=None, now=now,
    )  # fmt: skip
    seller_order.ready_at = now
    _track(db, shipment, ShipmentStatus.READY, actor_type=ActorType.SELLER, actor_user_id=member.user_id)  # fmt: skip
    _move(
        db, seller_order, SellerOrderStatus.DELIVERED, actor_type=ActorType.SELLER,
        actor_user_id=member.user_id, reason=None, now=now,
    )  # fmt: skip
    seller_order.delivered_at = now
    seller_order.problem_window_ends_at = now + timedelta(
        hours=settings_store.get_int(db, "orders.problem_window_hours")
    )
    shipment.delivered_at = now
    _track(db, shipment, ShipmentStatus.DELIVERED, actor_type=ActorType.SELLER, actor_user_id=member.user_id)  # fmt: skip
    for item in items:
        item.digital_released_at = now
        if item.id in keys:
            item.digital_key_encrypted = encrypt_text(keys[item.id])
        else:
            item.digital_asset_id = assets[item.id].id
    db.flush()

    # The payment, as the shop's word, as for any direct order.
    seller_order.paid_method = method
    seller_order.paid_at = now
    intent.status = IntentStatus.SUCCEEDED.value
    intent.method = method
    intent.settled_at = now
    db.add(
        PaymentAttempt(
            intent_id=intent.id,
            status="succeeded",
            raw_result={"recorded_by": "seller", "method": method},
            recorded_by_user_id=member.user_id,
        )
    )
    db.flush()
    # Never the key itself.
    audit.record_by(
        db, actor, "seller_order.record_payment", "seller_order", seller_order.id,
        after={"method": method, "amount_santim": intent.amount_santim,
               "digital_released": [str(item.id) for item in items]},
    )  # fmt: skip
    _notify_buyer(db, seller_order, order, "order.digital_released")
    staff_events.note_order(db, StaffEventKind.ORDER_DONE, seller_order)
    return seller_order


def _own_digital_part(
    db: Session, user: User, order_id: uuid.UUID, seller_order_id: uuid.UUID
) -> tuple[Order, SellerOrder]:
    """The signed-in buyer's own digital part, locked."""
    order = db.scalar(select(Order).where(Order.id == order_id, Order.buyer_user_id == user.id))
    if order is None:
        # The same answer for another buyer's order and one that does not exist.
        raise NotFound("order_not_found", "That order was not found.")
    seller_order = db.scalar(
        select(SellerOrder)
        .where(SellerOrder.id == seller_order_id, SellerOrder.order_id == order.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    if seller_order is None:
        raise NotFound("order_not_found", "That order was not found.")
    if not order.is_digital:
        raise Conflict("order_not_digital", "This order is paid when the goods are handed over.")
    return order, seller_order


def buyer_says_paid(
    db: Session,
    user: User,
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    *,
    method: str,
    reference: str,
    now: datetime | None = None,
) -> SellerOrder:
    """ "I have paid" on an accepted digital part (D-132): kept, and told to
    the shop at once. It releases nothing: only the shop's own record of the
    payment does (`_record_digital_payment`)."""
    order, seller_order = _own_digital_part(db, user, order_id, seller_order_id)
    now = now or _now()
    if paying.claim(db, seller_order, method=method, reference=reference, now=now):
        _notify_seller(db, seller_order, order, "order.digital_paid_for_seller")
    return seller_order


def seller_says_not_received(
    db: Session,
    seller: Seller,
    member: SellerMember,
    actor: Actor,
    seller_order_id: uuid.UUID,
    *,
    claim_id: uuid.UUID,
    now: datetime | None = None,
) -> SellerOrder:
    """The shop answers "I have paid" with "I have not received it" (D-132)."""
    seller_order = _own_seller_order(db, seller, member, seller_order_id)
    now = now or _now()
    if paying.not_received(db, seller_order, claim_id=claim_id, user_id=member.user_id, now=now):
        audit.record_by(
            db, actor, "seller_order.payment_not_received", "seller_order", seller_order.id,
            after={"claim_id": str(claim_id)},
        )  # fmt: skip
        _notify_buyer(db, seller_order, _parent(db, seller_order), "order.digital_not_received")
    return seller_order


def seller_ends_unpaid(
    db: Session,
    seller: Seller,
    member: SellerMember,
    seller_order_id: uuid.UUID,
    *,
    now: datetime | None = None,
) -> SellerOrder:
    """The buyer said they had paid, the shop found nothing, and the buyer did
    not come back: the shop ends the order (D-132, PROVISIONAL P-132-8). A
    person's own decision, never a job's."""
    seller_order = _own_seller_order(db, seller, member, seller_order_id)
    now = now or _now()
    paying.check_may_end(db, seller_order, now=now)
    _move(
        db, seller_order, SellerOrderStatus.CANCELLED, actor_type=ActorType.SELLER,
        actor_user_id=member.user_id, reason="payment_not_received", now=now,
    )  # fmt: skip
    _release_everything(
        db, [seller_order.id], actor_type=ActorType.SELLER, actor_user_id=member.user_id, now=now
    )
    _notify_buyer(db, seller_order, _parent(db, seller_order), "order.digital_ended_unpaid")
    return seller_order


def report_unreleased(
    db: Session,
    user: User,
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    *,
    description: str,
    now: datetime | None = None,
) -> SellerOrder:
    """The buyer paid, the shop is silent or says it received nothing: MarkX
    staff are asked to look (D-132). The part stays as it is, so the shop can
    still record the payment and the buyer can still cancel."""
    order, seller_order = _own_digital_part(db, user, order_id, seller_order_id)
    now = now or _now()
    if paying.report(db, seller_order, words=description, now=now):
        _notify_buyer(db, seller_order, order, "order.problem_reported")
        _notify_seller(db, seller_order, order, "order.digital_problem_for_seller")
        staff_events.note(
            db, StaffEventKind.DIGITAL_HELP, seller_id=seller_order.seller_id,
            seller_order_id=seller_order.id,
        )  # fmt: skip
    return seller_order


def staff_reissue_handover_code(
    db: Session, actor: Actor, seller_order_id: uuid.UUID, *, reason: str
) -> SellerOrder:
    """Staff issue the buyer a new code, after a lockout or a leak: the
    version rises, so the old code is dead, and the attempt count restarts."""
    seller_order = _lock_seller_order(db, seller_order_id)
    _refuse_staff_conflict(db, actor, seller_order, "shipment.reissue_handover_code")
    if seller_order.status not in AWAITING_HANDOVER:
        raise Conflict("order_not_awaiting_handover", "This order is not waiting for a handover.")
    shipment = _shipment(db, seller_order)
    before = shipment.code_version
    shipment.code_version += 1
    shipment.handover_attempts = 0
    db.flush()
    audit.record_by(
        db, actor, "shipment.reissue_handover_code", "shipment", shipment.id,
        before={"code_version": before}, after={"code_version": shipment.code_version, "reason": reason},
    )  # fmt: skip
    _notify_buyer(db, seller_order, _parent(db, seller_order), "order.handover_code_reissued")
    return seller_order


def new_codes_for_a_guest(db: Session, parts: Sequence[SellerOrder]) -> list[SellerOrder]:
    """The link that a wrong address got has ended, and could show the code for the door: each part
    that waits for it gets a new one (D-174). The caller holds the parts. The wrong tries that were
    counted stay counted: this opens no lock that staff should look at."""
    renewed = []
    for part in parts:
        if part.status not in AWAITING_HANDOVER:
            continue
        shipment = _shipment(db, part)
        before = shipment.code_version
        shipment.code_version += 1
        audit.record_by(
            db, Actor.system(), "shipment.reissue_handover_code", "shipment", shipment.id,
            before={"code_version": before},
            after={"code_version": shipment.code_version, "reason": "guest_link_ended"},
        )  # fmt: skip
        renewed.append(part)
    db.flush()
    return renewed


# -- problems on a delivered order (D.17, G.6, G.7: open_dispute, resolve_dispute) ----------


def dispute_case(db: Session, seller_order_id: uuid.UUID) -> DisputeCase | None:
    return db.scalar(select(DisputeCase).where(DisputeCase.seller_order_id == seller_order_id))


def open_dispute(
    db: Session,
    user: User,
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    *,
    problem_type: str,
    description: str,
    wish: str = "unknown",
    wrong: Mapping[uuid.UUID, int] | None = None,
    sizes: Mapping[uuid.UUID, uuid.UUID] | None = None,
    now: datetime | None = None,
) -> SellerOrder:
    """The buyer reports a problem on their own order (`settling.report`)."""
    from markx.orders import settling  # it is written with this module

    order = db.scalar(select(Order).where(Order.id == order_id, Order.buyer_user_id == user.id))
    if order is None:
        raise NotFound("order_not_found", "That order was not found.")
    seller_order = db.scalar(
        select(SellerOrder)
        .where(SellerOrder.id == seller_order_id, SellerOrder.order_id == order.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    if seller_order is None:
        raise NotFound("order_not_found", "That order was not found.")
    return settling.report(
        db, order, seller_order, user_id=user.id, problem_type=problem_type,
        description=description, wish=wish, wrong=wrong, sizes=sizes, now=now,
    )  # fmt: skip


def _add_dispute_message(
    db: Session,
    seller_order: SellerOrder,
    *,
    author_type: ActorType,
    user_id: uuid.UUID | None,
    body: str,
    idempotency_key: str | None,
) -> DisputeCase | None:
    """One side adds its account or evidence to an open case. The caller holds
    the seller order's lock, which is what guards the case. None: the same
    message was there already. Its answer was lost with the connection, and
    the same person sends it again with the same key (D-128), as an order
    (D.10); that is so also when the problem was decided in between."""
    case = dispute_case(db, seller_order.id)
    if case is None:
        raise NotFound("problem_not_found", "No problem was reported on this order.")
    if idempotency_key is not None:
        arrived = db.scalar(
            select(DisputeMessage.id).where(
                DisputeMessage.case_id == case.id,
                DisputeMessage.author_user_id == user_id,
                DisputeMessage.idempotency_key == idempotency_key,
            )
        )
        if arrived is not None:
            return None
    if case.status == CaseStatus.RESOLVED:
        raise Conflict("problem_already_resolved", "This problem has already ended.")
    db.add(
        DisputeMessage(
            case_id=case.id, author_type=author_type.value, author_user_id=user_id, body=body,
            idempotency_key=idempotency_key,
        )
    )  # fmt: skip
    db.flush()
    return case


def seller_reply_to_dispute(
    db: Session,
    seller: Seller,
    member: SellerMember,
    seller_order_id: uuid.UUID,
    *,
    body: str,
    idempotency_key: str | None = None,
) -> SellerOrder:
    """The seller answers a reported problem (S-16)."""
    seller_order = _own_seller_order(db, seller, member, seller_order_id)
    case = _add_dispute_message(
        db, seller_order, author_type=ActorType.SELLER, user_id=member.user_id, body=body,
        idempotency_key=idempotency_key,
    )  # fmt: skip
    if case is None:
        return seller_order
    if case.status == CaseStatus.OPEN:
        case.status = CaseStatus.SELLER_RESPONDED.value
        db.flush()
    _notify_buyer(db, seller_order, _parent(db, seller_order), "order.problem_seller_replied")
    return seller_order


def add_to_dispute(
    db: Session,
    order: Order,
    seller_order: SellerOrder,
    *,
    user_id: uuid.UUID | None,
    body: str,
    idempotency_key: str | None = None,
) -> None:
    """The buyer, or the guest whose order it is, adds to the open case. The caller holds the seller
    order's lock."""
    case = _add_dispute_message(
        db, seller_order, author_type=ActorType.BUYER, user_id=user_id, body=body,
        idempotency_key=idempotency_key,
    )  # fmt: skip
    if case is not None:
        _notify_seller(db, seller_order, order, "order.problem_buyer_added")


def buyer_add_to_dispute(
    db: Session,
    user: User,
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    *,
    body: str,
    idempotency_key: str | None = None,
) -> SellerOrder:
    """The buyer adds to their own open case."""
    order = db.scalar(select(Order).where(Order.id == order_id, Order.buyer_user_id == user.id))
    if order is None:
        raise NotFound("order_not_found", "That order was not found.")
    # Found together with the buyer's own order, so a stranger's guess never
    # locks someone else's row.
    seller_order = db.scalar(
        select(SellerOrder)
        .where(SellerOrder.id == seller_order_id, SellerOrder.order_id == order.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    if seller_order is None:
        raise NotFound("order_not_found", "That order was not found.")
    add_to_dispute(
        db, order, seller_order, user_id=user.id, body=body, idempotency_key=idempotency_key
    )
    return seller_order


def resolve_dispute(
    db: Session,
    actor: Actor,
    seller_order_id: uuid.UUID,
    *,
    decision: CaseDecision,
    reason: str,
    goods_returned: bool = False,
    amount_santim: int | None = None,
    happened: bool = True,
    sizes: Mapping[uuid.UUID, uuid.UUID] | None = None,
    now: datetime | None = None,
) -> SellerOrder:
    """Staff decide a reported problem (`settling.decide`)."""
    from markx.orders import settling  # it is written with this module

    return settling.decide(
        db, actor, seller_order_id, decision=decision, reason=reason,
        goods_returned=goods_returned, amount_santim=amount_santim, happened=happened, sizes=sizes, now=now,
    )  # fmt: skip


# -- the tracking page by secure link (D.14, C-10) ------------------------------------------


@dataclass(frozen=True, slots=True)
class TrackingLink:
    path: str
    expires_at: datetime


def _tracking_signature(order_id: uuid.UUID, expires: int) -> str:
    return sign("order-tracking-link", str(order_id), str(expires), length=43)


# The link in an email about a guest's order is of a kind of its own (D-174): it names the version
# that it is of, and ends when a corrected address or "This is not mine" begins the next one.
_BY_MAIL = re.compile(r"m(\d{1,6})-[A-Za-z0-9_-]{43}")


def _mail_signature(order_id: uuid.UUID, expires: int, version: int) -> str:
    said = sign("order-mail-link", str(order_id), str(expires), str(version), length=43)
    return f"m{version}-{said}"


def mail_version(signature: str) -> int | None:
    """Which version of an email's link this is; None for every other link of the order."""
    found = _BY_MAIL.fullmatch(signature)
    return int(found.group(1)) if found is not None else None


def _signature_holds(db: Session, order_id: uuid.UUID, expires: int, signature: str) -> bool:
    version = mail_version(signature)
    if version is None:
        return constant_time_equal(signature, _tracking_signature(order_id, expires))
    if not constant_time_equal(signature, _mail_signature(order_id, expires, version)):
        return False
    return _mail_version_now(db, order_id) == version


def _mail_version_now(db: Session, order_id: uuid.UUID) -> int | None:
    return db.scalar(
        select(KeptOrder.link_version).where(
            KeptOrder.order_id == order_id, KeptOrder.channel == KeptChannel.EMAIL.value
        )
    )


def _link_invalid() -> NotFound:
    return NotFound("tracking_link_invalid", "This link is not valid any more.")


def refuse_an_ended_link(db: Session, order_id: uuid.UUID, signature: str) -> None:
    """Once more, after a wait or right before an answer goes out: whoever ends the links holds
    every part of the order (D-174), so while one is held here, none can end."""
    version = mail_version(signature)
    if version is not None and _mail_version_now(db, order_id) != version:
        raise _link_invalid()


def issue_tracking_link(
    order: Order, *, now: datetime | None = None, mail: int | None = None
) -> TrackingLink:
    """A link to the buyer's order page that needs no sign-in. It cannot be
    guessed (a 256-bit signature over the order id and its expiry), it shows
    only what the buyer needs, and it never shows the handover code. `mail`: the version of a link
    that goes into an email."""
    expires = int((now or _now()).timestamp()) + TRACKING_LINK_SECONDS
    signature = (
        _tracking_signature(order.id, expires)
        if mail is None
        else _mail_signature(order.id, expires, mail)
    )
    return TrackingLink(
        path=f"/api/v1/track/{order.id}?expires={expires}&signature={signature}",
        expires_at=datetime.fromtimestamp(expires, UTC),
    )


def open_tracking_link(
    db: Session, order_id: uuid.UUID, *, expires: int, signature: str, now: datetime | None = None
) -> Order:
    """The order behind a tracking link, or "not found" for a link that is
    forged, expired, ended (D-174) or for an order that does not exist: one answer for all."""
    moment = int((now or _now()).timestamp())
    if not _signature_holds(db, order_id, expires, signature):
        raise _link_invalid()
    if expires < moment or expires > moment + TRACKING_LINK_SECONDS:
        raise _link_invalid()
    order = db.get(Order, order_id)
    # Its buyer had it deleted (D-204): the link opens nothing any more.
    if order is None or order.forgotten_at is not None:
        raise _link_invalid()
    return order
