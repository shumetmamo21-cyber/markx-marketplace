"""Offers and inventory (blueprint D.7, G.4, G.9, P7).

An offer is one seller's terms for one variant. Many sellers attach offers to
the same variant; each controls only its own price and stock.

Functions that take a `Seller` trust the caller to have loaded it for the
person acting (routes use `require_seller`). An offer is always looked up
together with the seller it must belong to, so another seller's offer id is
simply "not found".

Locking. An offer row is locked with FOR NO KEY UPDATE (`key_share=True`),
never plain FOR UPDATE. A stock movement's foreign key takes a key-share lock
on its offer; a plain FOR UPDATE would block that, and a seller editing an
offer while a buyer holds its stock would deadlock (a test reproduces it).

Stock rules (G.9), enforced here and by CHECK constraints on `inventory`:

* Stock changes only through this module, and every change writes an
  `inventory_movements` row in the same transaction.
* `hold_stock` is one conditional UPDATE that succeeds only if enough is
  free. Two buyers racing for the last unit cannot both win, whatever the
  isolation level, because the second UPDATE waits for the first and then
  sees its result.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import EllipsisType

from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from markx.audit.service import Actor, record_by
from markx.catalog.models import Product, ProductStatus, ProductVariant
from markx.core import settings_store
from markx.core.brand import BRAND
from markx.core.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from markx.core.ids import uuid7
from markx.images import copies
from markx.notifications import service as notifications
from markx.offers import digital, family, reminders, shelf
from markx.offers.models import (
    MOST_OF_A_LINE,
    Condition,
    DigitalDelivery,
    Inventory,
    InventoryMovement,
    MovementReason,
    Offer,
    OfferPriceHistory,
    OfferStatus,
)
from markx.search import service as search
from markx.sellers.models import Seller, SellerMember, SellerRole, SellerStatus
from markx.trust import conflict

MAX_PRICE_SANTIM = 10_000_000_000  # ETB 100 million: a typing mistake, not a price
MAX_STOCK = 1_000_000
# Blueprint D.3: used phones only from Level 2 upward.
# PROVISIONAL (F-04, D-083): every used item needs Level 2, in every category,
# not only phones; narrow it per category later if one needs it.
#   The engineer's guess at the founder's request; THE FOUNDER MUST CONFIRM OR
#   CHANGE IT BEFORE MARKX GOES LIVE.
USED_GOODS_MIN_LEVEL = 2


def _now() -> datetime:
    return datetime.now(UTC)


# -- guards ----------------------------------------------------------------------


def _require_trading(seller: Seller) -> None:
    """Only an approved, unsuspended seller changes its listings."""
    if seller.status != SellerStatus.ACTIVE:
        raise Conflict(
            "seller_not_active", "Your store must be approved and active to manage offers."
        )


# The same guard for a shop's own listing (D-114).
require_trading = _require_trading


def _check_price(price_santim: int) -> None:
    if not 0 < price_santim <= MAX_PRICE_SANTIM:
        raise ValidationFailed("price_invalid", "Enter a price above zero.")


def _check_condition(seller: Seller, condition: str) -> None:
    if condition == Condition.USED and seller.verification_level < USED_GOODS_MIN_LEVEL:
        raise PermissionDenied(
            "used_goods_need_level_two", "Used items can be sold from verification level 2."
        )


# The same rule for a shop's own listing (D-114), checked before its product
# and photos are made.
check_condition = _check_condition


def get_own_offer(
    db: Session, seller_id: uuid.UUID, offer_id: uuid.UUID, *, lock: bool = False
) -> Offer:
    query = select(Offer).where(Offer.id == offer_id, Offer.seller_id == seller_id)
    if lock:
        query = query.with_for_update(key_share=True)
    offer = db.scalar(query)
    if offer is None:
        raise NotFound("offer_not_found", "That offer was not found.")
    return offer


def _own_offers(db: Session, seller_id: uuid.UUID, offer_id: uuid.UUID) -> list[Offer]:
    """The shop's offer, locked, and behind it the other sizes of the same product (D-209): what the
    shop says of a product it says of all of them."""
    offers = family.locked(db, offer_id, seller_id=seller_id)
    if not offers:
        raise NotFound("offer_not_found", "That offer was not found.")
    return offers


def _offer_snapshot(offer: Offer) -> dict[str, object]:
    return {
        "status": offer.status,
        "price_santim": offer.price_santim,
        "condition": offer.condition,
        "warranty_months": offer.warranty_months,
        "delivers_by_seller_rider": offer.delivers_by_seller_rider,
        "delivers_by_partner_courier": offer.delivers_by_partner_courier,
        "offers_shop_collection": offer.offers_shop_collection,
        "own_town_only": offer.own_town_only,
        "made_to_order_days": offer.made_to_order_days,
        "digital_delivery": offer.digital_delivery,
        "most_per_order": offer.most_per_order,
    }


# -- stock primitives ------------------------------------------------------------


def _movement(
    db: Session,
    offer_id: uuid.UUID,
    *,
    delta_on_hand: int,
    delta_reserved: int,
    on_hand_after: int,
    reserved_after: int,
    reason: MovementReason,
    reference_type: str | None,
    reference_id: uuid.UUID | None,
    actor_user_id: uuid.UUID | None,
) -> None:
    # Search keeps "in stock" and the lowest in-stock price: only a move that
    # takes an offer in or out of stock changes a search document.
    available_after = on_hand_after - reserved_after
    available_before = available_after - delta_on_hand + delta_reserved
    if (available_before > 0) != (available_after > 0):
        search.queue_for_offers(db, [offer_id])
    db.add(
        InventoryMovement(
            offer_id=offer_id,
            delta_on_hand=delta_on_hand,
            delta_reserved=delta_reserved,
            on_hand_after=on_hand_after,
            reserved_after=reserved_after,
            reason=reason.value,
            reference_type=reference_type,
            reference_id=reference_id,
            actor_user_id=actor_user_id,
            # The wall clock at the moment of writing, not the transaction's
            # start time: every movement is written while its inventory row is
            # locked, so this orders an offer's movements exactly, even several
            # written by one transaction.
            created_at=func.clock_timestamp(),
        )
    )
    db.flush()


_HOLD = text(
    """
    update inventory
       set reserved = reserved + :qty, updated_at = now()
     where offer_id = :offer_id
       and on_hand - reserved >= :qty
    returning on_hand, reserved
    """
)
_RELEASE = text(
    """
    update inventory
       set reserved = reserved - :qty, updated_at = now()
     where offer_id = :offer_id
       and reserved >= :qty
    returning on_hand, reserved
    """
)
_COMMIT = text(
    """
    update inventory
       set reserved = reserved - :qty, on_hand = on_hand - :qty, updated_at = now()
     where offer_id = :offer_id
       and reserved >= :qty
    returning on_hand, reserved
    """
)


_TAKE_BACK = text(
    """
    update inventory
       set on_hand = on_hand + :qty, updated_at = now()
     where offer_id = :offer_id
       and on_hand + :qty <= :at_most
    returning on_hand, reserved
    """
)


def _positive(quantity: int) -> None:
    if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity <= 0:
        raise ValueError("quantity must be a whole number above zero")


def hold_stock(
    db: Session,
    offer_id: uuid.UUID,
    quantity: int,
    *,
    reference_type: str | None = None,
    reference_id: uuid.UUID | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> bool:
    """Reserve stock for an order line (blueprint G.9).

    Returns False when not enough is free; the caller then rolls the whole
    order back. Checkout must call this for its lines in a fixed order (by
    offer id) so two orders can never deadlock.
    """
    _positive(quantity)
    row = db.execute(_HOLD, {"offer_id": offer_id, "qty": quantity}).first()
    if row is None:
        return False
    _movement(
        db, offer_id, delta_on_hand=0, delta_reserved=quantity, on_hand_after=row.on_hand,
        reserved_after=row.reserved, reason=MovementReason.RESERVE,
        reference_type=reference_type, reference_id=reference_id, actor_user_id=actor_user_id,
    )  # fmt: skip
    return True


def release_stock(
    db: Session,
    offer_id: uuid.UUID,
    quantity: int,
    *,
    reference_type: str | None = None,
    reference_id: uuid.UUID | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> None:
    """Give held stock back: the order was declined, cancelled or expired."""
    _positive(quantity)
    row = db.execute(_RELEASE, {"offer_id": offer_id, "qty": quantity}).first()
    if row is None:
        raise RuntimeError(f"offer {offer_id} does not hold {quantity} reserved units to release")
    _movement(
        db, offer_id, delta_on_hand=0, delta_reserved=-quantity, on_hand_after=row.on_hand,
        reserved_after=row.reserved, reason=MovementReason.RELEASE,
        reference_type=reference_type, reference_id=reference_id, actor_user_id=actor_user_id,
    )  # fmt: skip


def commit_stock(
    db: Session,
    offer_id: uuid.UUID,
    quantity: int,
    *,
    reference_type: str | None = None,
    reference_id: uuid.UUID | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> None:
    """Held stock leaves the shop: the order completed."""
    _positive(quantity)
    row = db.execute(_COMMIT, {"offer_id": offer_id, "qty": quantity}).first()
    if row is None:
        raise RuntimeError(f"offer {offer_id} does not hold {quantity} reserved units to commit")
    _movement(
        db, offer_id, delta_on_hand=-quantity, delta_reserved=-quantity,
        on_hand_after=row.on_hand, reserved_after=row.reserved, reason=MovementReason.COMMIT,
        reference_type=reference_type, reference_id=reference_id, actor_user_id=actor_user_id,
    )  # fmt: skip


def take_back(
    db: Session,
    offer_id: uuid.UUID,
    quantity: int,
    *,
    reference_type: str | None = None,
    reference_id: uuid.UUID | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> None:
    """Goods that had left came back, and the shop says that they are good to sell (D-176)."""
    _positive(quantity)
    row = db.execute(
        _TAKE_BACK, {"offer_id": offer_id, "qty": quantity, "at_most": MAX_STOCK}
    ).first()
    if row is None:
        raise ValidationFailed("stock_invalid", "Your stock count would be too high. Correct it.")
    _movement(
        db, offer_id, delta_on_hand=quantity, delta_reserved=0, on_hand_after=row.on_hand,
        reserved_after=row.reserved, reason=MovementReason.RETURNED,
        reference_type=reference_type, reference_id=reference_id, actor_user_id=actor_user_id,
    )  # fmt: skip


def set_in_shop(
    db: Session,
    offer: Offer,
    in_shop: int | None,
    *,
    reason: MovementReason,
    actor_user_id: uuid.UUID | None,
) -> Inventory:
    """Set the counted stock: what is in the shop now (D-185, `shelf`). The pieces that are held and
    away, with a rider or already with their buyer, are added to it. The row lock makes the
    read-then-write safe against a concurrent hold, which waits and then sees the new count; and
    against an order that completes, comes back or ends in the same moment, because each of them
    changes this row too: where those pieces are is asked after the row is held. `None`: only those that
    orders hold are left (D-212)."""
    if in_shop is not None and not 0 <= in_shop <= MAX_STOCK:
        raise ValidationFailed("stock_invalid", "Enter a stock count from 0 upward.")
    inventory = db.scalar(
        select(Inventory)
        .where(Inventory.offer_id == offer.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    assert inventory is not None, "an offer is always created with its inventory row"
    elsewhere = shelf.away(db, [offer.id]).get(offer.id, shelf.NOTHING).pieces
    kept = inventory.reserved - elsewhere
    if in_shop is None:
        in_shop = max(kept, 0)
    if in_shop < kept:
        raise Conflict(
            "stock_below_reserved",
            f"{kept} units in the shop are kept for open orders; stock cannot go below that.",
            details={
                "reserved": kept,
                "orders": shelf.kept_for(db, offer.id),
                "offer_id": str(offer.id),
            },
        )
    on_hand = in_shop + elsewhere
    delta = on_hand - inventory.on_hand
    if delta != 0:
        inventory.on_hand = on_hand
        db.flush()
        _movement(
            db, offer.id, delta_on_hand=delta, delta_reserved=0, on_hand_after=on_hand,
            reserved_after=inventory.reserved, reason=reason, reference_type=None,
            reference_id=None, actor_user_id=actor_user_id,
        )  # fmt: skip
    return inventory


# -- offers (seller) -------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class OfferInput:
    variant_id: uuid.UUID
    condition: str
    price_santim: int
    quantity: int
    warranty_months: int = 0
    warranty_note: str | None = None
    delivers_by_seller_rider: bool = False
    delivers_by_partner_courier: bool = False
    offers_shop_collection: bool = True
    own_town_only: bool = False
    low_stock_threshold: int = 2
    # Made after the order, in about this many days (D-114): a shop's own
    # listing only; no stock count then.
    made_to_order_days: int | None = None
    # A digital item (D-115): a shop's own listing only, new, never carried,
    # never made to order, and with no stock count.
    digital_delivery: str | None = None
    # How many of it one order may take at most (D-215); None: as many as there are.
    most_per_order: int | None = None


MADE_TO_ORDER_MAX_DAYS = 90  # PROVISIONAL P-114-5


def check_made_to_order_days(days: int | None) -> None:
    if days is not None and not 1 <= days <= MADE_TO_ORDER_MAX_DAYS:
        raise ValidationFailed(
            "made_to_order_days_invalid",
            f"Say how many days you need to make it: 1 to {MADE_TO_ORDER_MAX_DAYS}.",
        )


def _check_delivery(rider: bool, courier: bool, collection: bool) -> None:
    if not (rider or courier or collection):
        raise ValidationFailed(
            "delivery_option_required", "Choose at least one way for the buyer to get the item."
        )


check_delivery = _check_delivery


def check_most_per_order(most: int | None) -> None:
    if most is not None and not 1 <= most <= MOST_OF_A_LINE:
        raise ValidationFailed(
            "most_per_order_invalid",
            f"Say how many one order may take at most: 1 to {MOST_OF_A_LINE}, or leave it empty.",
        )


def check_digital(data: OfferInput) -> None:
    """A digital item (D-115) is new, is not made to order and is never
    carried or collected: it is released on MarkX when the shop records the
    payment. The database holds the same (`ck_offers_digital_is_new_and_not_carried`)."""
    if data.digital_delivery not in {kind.value for kind in DigitalDelivery}:
        raise ValidationFailed(
            "digital_delivery_invalid", "Choose a file, a licence key or a download link."
        )
    if data.condition != Condition.NEW:
        raise ValidationFailed("digital_is_new", "A digital item is always new.")
    if data.made_to_order_days is not None:
        raise ValidationFailed("digital_not_made_to_order", "A digital item is not made to order.")
    if (
        data.delivers_by_seller_rider
        or data.delivers_by_partner_courier
        or (data.offers_shop_collection)
    ):
        raise ValidationFailed(
            "digital_not_carried", f"A digital item is released on {BRAND}, never delivered."
        )


def create_offer(
    db: Session, actor: Actor, seller: Seller, data: OfferInput, *, own_listing: bool = False
) -> Offer:
    """Attach the seller's offer to an approved product's variant (S-04).

    One offer per seller, variant and condition: the unique constraint decides,
    so two simultaneous requests cannot create two. An offer the seller removed
    earlier is brought back with the new terms instead.

    A shop's own listing (D-114) has exactly one offer, its owner's, made with
    the listing (`own_listing`); no other offer ever attaches to it, and an
    offer is made to order only there.
    """
    _require_trading(seller)
    _check_price(data.price_santim)
    _check_condition(seller, data.condition)
    if data.digital_delivery is None:
        _check_delivery(
            data.delivers_by_seller_rider, data.delivers_by_partner_courier,
            data.offers_shop_collection,
        )  # fmt: skip
    else:
        check_digital(data)
    check_made_to_order_days(data.made_to_order_days)
    check_most_per_order(data.most_per_order)
    if not 0 <= data.quantity <= MAX_STOCK:
        raise ValidationFailed("stock_invalid", "Enter a stock count from 0 upward.")
    found = db.execute(
        select(ProductVariant, Product)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(ProductVariant.id == data.variant_id)
    ).first()
    if found is None or not found[0].is_active or found[1].status != ProductStatus.APPROVED:
        # A draft, a proposal still in review and an archived product all look
        # the same to a seller: there is nothing to attach an offer to.
        raise NotFound("variant_not_found", "That product version was not found.")
    owner = found[1].owner_seller_id
    if (owner is not None) != own_listing or (owner is not None and owner != seller.id):
        # Another shop's own listing looks like nothing at all (D-114).
        raise NotFound("variant_not_found", "That product version was not found.")
    if data.made_to_order_days is not None and not own_listing:
        raise ValidationFailed(
            "made_to_order_listing_only", "Only your own listing can be made to order."
        )
    if data.digital_delivery is not None and not own_listing:
        raise ValidationFailed("digital_listing_only", "Only your own listing can be digital.")

    now = _now()
    existing = db.scalar(
        select(Offer)
        .where(
            Offer.seller_id == seller.id,
            Offer.variant_id == data.variant_id,
            Offer.condition == data.condition,
        )
        .with_for_update(key_share=True)
    )
    if existing is not None:
        if existing.status != OfferStatus.REMOVED:
            raise Conflict(
                "offer_exists",
                "You already have an offer for this version and condition.",
                details={"offer_id": str(existing.id)},
            )
        if existing.removed_by_staff_at is not None:
            # Moderation holds: only staff can let this listing return.
            raise PermissionDenied(
                "offer_removed_by_staff",
                f"{BRAND} staff took this listing down. Contact support to list it again.",
                details={"offer_id": str(existing.id)},
            )
        offer, old_price = existing, existing.price_santim
        offer.status = OfferStatus.ACTIVE
        offer.price_santim = data.price_santim
        offer.price_confirmed_at = now
        offer.stock_confirmed_at = now
        action = "offer.relist"
    else:
        offer, old_price = Offer(
            id=uuid7(), seller_id=seller.id, variant_id=data.variant_id, condition=data.condition,
            price_santim=data.price_santim, status=OfferStatus.ACTIVE,
            price_confirmed_at=now, stock_confirmed_at=now,
        ), None  # fmt: skip
        db.add(offer)
        action = "offer.create"
    offer.warranty_months = data.warranty_months
    offer.warranty_note = data.warranty_note
    offer.delivers_by_seller_rider = data.delivers_by_seller_rider
    offer.delivers_by_partner_courier = data.delivers_by_partner_courier
    offer.offers_shop_collection = data.offers_shop_collection
    offer.own_town_only = data.own_town_only and data.digital_delivery is None
    offer.made_to_order_days = data.made_to_order_days
    offer.digital_delivery = data.digital_delivery
    # A digital item is one copy (D-115).
    offer.most_per_order = data.most_per_order if data.digital_delivery is None else None
    try:
        db.flush()
    except IntegrityError as exc:
        # Lost a race with an identical request: the unique constraint held.
        db.rollback()
        raise Conflict(
            "offer_exists", "You already have an offer for this version and condition."
        ) from exc

    if existing is None:
        db.add(
            Inventory(offer_id=offer.id, on_hand=0, low_stock_threshold=data.low_stock_threshold)
        )
        db.flush()
    else:
        db.execute(
            update(Inventory)
            .where(Inventory.offer_id == offer.id)
            .values(low_stock_threshold=data.low_stock_threshold)
        )
    reason = MovementReason.INITIAL if existing is None else MovementReason.SELLER_ADJUST
    set_in_shop(db, offer, data.quantity, reason=reason, actor_user_id=actor.user_id)
    if old_price != data.price_santim:
        db.add(
            OfferPriceHistory(
                offer_id=offer.id, old_price_santim=old_price, new_price_santim=data.price_santim,
                changed_by_user_id=actor.user_id, changed_at=now,
            )
        )  # fmt: skip
    db.flush()
    record_by(
        db, actor, action, "offer", offer.id,
        after={**_offer_snapshot(offer), "seller_id": str(seller.id),
               "variant_id": str(offer.variant_id), "quantity": data.quantity},
    )  # fmt: skip
    return offer


def update_offer(
    db: Session,
    actor: Actor,
    seller: Seller,
    offer_id: uuid.UUID,
    *,
    price_santim: int | None = None,
    warranty_months: int | None = None,
    warranty_note: str | None = None,
    delivers_by_seller_rider: bool | None = None,
    delivers_by_partner_courier: bool | None = None,
    offers_shop_collection: bool | None = None,
    own_town_only: bool | None = None,
    most_per_order: int | EllipsisType | None = ...,
) -> Offer:
    """Quick edit (S-04, S-24). A price change is written to the price
    history and counts as confirming the price. `most_per_order`: None takes the limit away, and left out it
    stays as it is."""
    _require_trading(seller)
    offers = _own_offers(db, seller.id, offer_id)
    first = offers[0]
    if first.status == OfferStatus.REMOVED:
        raise Conflict("offer_removed", "That offer was removed. Create it again to relist.")
    if first.digital_delivery is not None and (
        delivers_by_seller_rider or delivers_by_partner_courier or offers_shop_collection
    ):
        raise ValidationFailed(
            "digital_not_carried", f"A digital item is released on {BRAND}, never delivered."
        )
    now = _now()
    if price_santim is not None:
        _check_price(price_santim)
    for offer in offers:
        before = _offer_snapshot(offer)
        # The price of all: a size with a price of its own keeps it (D-209).
        if price_santim is not None and not offer.own_price:
            change_price(db, actor, offer, price_santim, now)
        if price_santim is not None:
            # Sending the price, changed or not, is the seller confirming it.
            offer.price_confirmed_at = now
            if offer.status == OfferStatus.STALE:
                offer.status = OfferStatus.ACTIVE
        if warranty_months is not None:
            offer.warranty_months = warranty_months
        if warranty_note is not None:
            offer.warranty_note = warranty_note or None
        if delivers_by_seller_rider is not None:
            offer.delivers_by_seller_rider = delivers_by_seller_rider
        if delivers_by_partner_courier is not None:
            offer.delivers_by_partner_courier = delivers_by_partner_courier
        if offers_shop_collection is not None:
            offer.offers_shop_collection = offers_shop_collection
        if own_town_only is not None:
            offer.own_town_only = own_town_only and offer.digital_delivery is None
        if most_per_order is not ...:
            check_most_per_order(most_per_order)
            offer.most_per_order = most_per_order if offer.digital_delivery is None else None
        if offer.digital_delivery is None:
            _check_delivery(
                offer.delivers_by_seller_rider, offer.delivers_by_partner_courier,
                offer.offers_shop_collection,
            )  # fmt: skip
        db.flush()
        after = _offer_snapshot(offer)
        if after != before:
            record_by(db, actor, "offer.update", "offer", offer.id, before=before, after=after)
    return first


def change_price(db: Session, actor: Actor, offer: Offer, price_santim: int, now: datetime) -> None:
    """Another price, written to the price history. The caller holds the offer."""
    if price_santim == offer.price_santim:
        return
    _check_price(price_santim)
    db.add(
        OfferPriceHistory(
            offer_id=offer.id, old_price_santim=offer.price_santim,
            new_price_santim=price_santim, changed_by_user_id=actor.user_id, changed_at=now,
        )
    )  # fmt: skip
    offer.price_santim = price_santim


def set_stock(
    db: Session,
    actor: Actor,
    seller: Seller,
    offer_id: uuid.UUID,
    *,
    on_hand: int | None,
    low_stock_threshold: int | None = None,
) -> Inventory:
    """The seller counts the shelf and types the number (`adjust_stock`, G.7): `on_hand` is what is
    in the shop now (D-185). Stock held for open orders stays held. `None`: nothing else is left (D-212)."""
    _require_trading(seller)
    offer = get_own_offer(db, seller.id, offer_id, lock=True)
    if offer.status == OfferStatus.REMOVED:
        raise Conflict("offer_removed", "That offer was removed. Create it again to relist.")
    inventory = set_in_shop(
        db, offer, on_hand, reason=MovementReason.SELLER_ADJUST, actor_user_id=actor.user_id
    )
    if low_stock_threshold is not None:
        inventory.low_stock_threshold = low_stock_threshold
    offer.stock_confirmed_at = _now()
    db.flush()
    return inventory


def _change_status(
    db: Session, actor: Actor, offer: Offer, new_status: OfferStatus, action: str,
    *, reason: str | None = None,
) -> Offer:  # fmt: skip
    before = {"status": offer.status}
    offer.status = new_status.value
    db.flush()
    after: dict[str, object] = {"status": offer.status}
    if reason is not None:
        after["reason"] = reason
    record_by(db, actor, action, "offer", offer.id, before=before, after=after)
    return offer


def pause_offer(db: Session, actor: Actor, seller: Seller, offer_id: uuid.UUID) -> Offer:
    _require_trading(seller)
    offers = _own_offers(db, seller.id, offer_id)
    live = [one for one in offers if one.status in (OfferStatus.ACTIVE, OfferStatus.STALE)]
    if not live:
        raise Conflict("offer_not_live", "Only a live offer can be paused.")
    for offer in live:
        _change_status(db, actor, offer, OfferStatus.PAUSED, "offer.pause")
    return offers[0]


def resume_offer(db: Session, actor: Actor, seller: Seller, offer_id: uuid.UUID) -> Offer:
    """Resuming is a statement that the price and stock are right today."""
    _require_trading(seller)
    offers = _own_offers(db, seller.id, offer_id)
    paused = [one for one in offers if one.status == OfferStatus.PAUSED]
    if not paused:
        raise Conflict("offer_not_paused", "Only a paused offer can be resumed.")
    if not all(digital.ready_to_sell(db, offer) for offer in paused):
        # A digital file or link listing goes on sale only with what it sells (D-115).
        raise Conflict("digital_file_missing", "Add the file or link this listing sells first.")
    now = _now()
    for offer in paused:
        offer.price_confirmed_at = offer.stock_confirmed_at = now
        _change_status(db, actor, offer, OfferStatus.ACTIVE, "offer.resume")
    return offers[0]


def remove_offer(db: Session, actor: Actor, seller: Seller, offer_id: uuid.UUID) -> Offer:
    """Take the offer down. The row stays: orders and price history point at it."""
    offers = [
        one for one in _own_offers(db, seller.id, offer_id) if one.status != OfferStatus.REMOVED
    ]
    if not offers:
        raise Conflict("offer_removed", "That offer was already removed.")
    for offer in offers:
        take_out(db, actor, offer)
    return offers[0]


def take_out(db: Session, actor: Actor, offer: Offer) -> None:
    """The shop sells this one no more. The caller holds it."""
    _change_status(db, actor, offer, OfferStatus.REMOVED, "offer.remove")


def confirm_offers(
    db: Session, actor: Actor, seller: Seller, offer_ids: list[uuid.UUID] | None = None
) -> int:
    """The one-tap check-in (S-08): "my prices and stock are still right".

    Confirms the given offers, or every live one, and brings stale offers
    back. Paused and removed offers are left alone. Returns how many; a product in several
    sizes is one, and is confirmed with all of them (D-209).
    """
    _require_trading(seller)
    now = _now()
    # Lock the rows in id order before changing them. Two statements that each
    # update many offers (this one and the stale-offer job) could otherwise
    # lock the same rows in different orders and deadlock.
    query = (
        select(Offer.id)
        .where(
            Offer.seller_id == seller.id,
            Offer.status.in_((OfferStatus.ACTIVE, OfferStatus.STALE)),
        )
        .order_by(Offer.id)
        .with_for_update(key_share=True)
    )
    if offer_ids is not None:
        query = query.where(Offer.id.in_(family.ids(db, offer_ids)))
    locked = list(db.scalars(query))
    if not locked:
        return 0
    db.execute(
        update(Offer)
        .where(Offer.id.in_(locked))
        .values(
            status=OfferStatus.ACTIVE,
            price_confirmed_at=now,
            stock_confirmed_at=now,
            updated_at=now,
        )
    )
    search.queue_for_offers(db, locked)
    products = (
        db.scalar(
            select(func.count(family.LINE.distinct()))
            .select_from(Offer)
            .join(ProductVariant, ProductVariant.id == Offer.variant_id)
            .join(Product, Product.id == ProductVariant.product_id)
            .where(Offer.id.in_(locked))
        )
        or 0
    )
    record_by(db, actor, "offer.confirm", "seller", seller.id, after={"offers": products})
    return products


# -- staff moderation --------------------------------------------------------------


def staff_remove_offer(db: Session, actor: Actor, offer_id: uuid.UUID, *, reason: str) -> Offer:
    """Listing moderation (AD-03): staff take an offer down, with a reason."""
    # Every size of it, also one that the shop has taken out (D-209).
    offers = family.locked(db, offer_id, taken_out_too=True)
    if not offers:
        raise NotFound("offer_not_found", "That offer was not found.")
    offer = offers[0]
    conflict.refuse_conflict(
        db, actor, action="offer.staff_remove", target_type="offer", target_id=offer.id,
        seller_ids=[offer.seller_id],
    )  # fmt: skip
    if offer.removed_by_staff_at is not None:
        raise Conflict("offer_removed", "That offer was already removed.")
    # An offer the seller removed first is held too: removing it yourself
    # must not be a way to dodge a takedown and list it again tomorrow.
    now = _now()
    for one in offers:
        one.removed_by_staff_at = now
        _change_status(db, actor, one, OfferStatus.REMOVED, "offer.staff_remove", reason=reason)
    copies.queue_for_offer(db, offer)  # its photos' public copies go (D-137)
    _notify_owner(db, offer, "offer.removed_by_staff")
    return offer


def staff_restore_offer(db: Session, actor: Actor, offer_id: uuid.UUID, *, reason: str) -> Offer:
    """Staff lift a takedown. Nothing is published by this: the offer stays
    removed, and the seller may list it again with today's price and stock."""
    offers = family.locked(db, offer_id, taken_out_too=True)
    if not offers:
        raise NotFound("offer_not_found", "That offer was not found.")
    offer = offers[0]
    conflict.refuse_conflict(
        db, actor, action="offer.staff_restore", target_type="offer", target_id=offer.id,
        seller_ids=[offer.seller_id],
    )  # fmt: skip
    if offer.removed_by_staff_at is None:
        raise Conflict("offer_not_held", "That offer was not taken down by staff.")
    for one in offers:
        one.removed_by_staff_at = None
        db.flush()
        record_by(
            db, actor, "offer.staff_restore", "offer", one.id,
            before={"held": True}, after={"held": False, "reason": reason},
        )  # fmt: skip
    copies.queue_for_offer(db, offer)  # ... and are made again
    _notify_owner(db, offer, "offer.restored_by_staff")
    return offer


def _notify_owner(db: Session, offer: Offer, template: str) -> None:
    owner = db.scalar(
        select(SellerMember.user_id).where(
            SellerMember.seller_id == offer.seller_id,
            SellerMember.role == SellerRole.OWNER,
            SellerMember.is_active,
        )
    )
    if owner is not None:
        notifications.notify(
            db, owner, template, {"seller_id": str(offer.seller_id), "offer_id": str(offer.id)}
        )


# -- scheduled ---------------------------------------------------------------------


def mark_stale_offers(db: Session, *, now: datetime | None = None) -> int:
    """Scheduled job (`expire_stale`, G.7): an offer whose price was not
    confirmed for `offers.stale_after_days` is hidden until the seller checks
    in (blueprint D.7), once its shop was warned on an earlier day (D-139).
    Returns how many offers went stale."""
    now = now or _now()
    limit = settings_store.get_int(db, "offers.stale_after_days")
    cutoff = now - timedelta(days=limit)
    # Rows are locked in id order (see `confirm_offers`). An offer its seller
    # is editing this instant is skipped: the edit confirms it, and if not,
    # the next run picks it up. The job never waits on a seller.
    stale = list(
        db.scalars(
            select(Offer.id)
            .where(
                Offer.status == OfferStatus.ACTIVE,
                Offer.price_confirmed_at < cutoff,
                reminders.may_be_hidden(db, now, limit),
            )
            .order_by(Offer.id)
            .with_for_update(key_share=True, skip_locked=True)
        )
    )
    if stale:
        # With a size go the others of its product (D-209), but never by waiting for somebody: whoever
        # holds one of them is changing it.
        stale += db.scalars(
            select(Offer.id)
            .where(
                Offer.id.in_(set(family.ids(db, stale)) - set(stale)),
                Offer.status == OfferStatus.ACTIVE,
                Offer.price_confirmed_at < cutoff,
            )
            .order_by(Offer.id)
            .with_for_update(key_share=True, skip_locked=True)
        ).all()
        db.execute(
            update(Offer)
            .where(Offer.id.in_(stale))
            .values(status=OfferStatus.STALE, updated_at=now, hidden_at=now)
        )
        search.queue_for_offers(db, stale)
    if stale:
        record_by(
            db, Actor.system(), "offer.mark_stale", "offers", "batch",
            after={"offers": len(stale), "cutoff": cutoff.isoformat()},
        )  # fmt: skip
    reminders.note_unwarned(db, now, cutoff)
    return len(stale)
