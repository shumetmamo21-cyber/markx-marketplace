"""Read queries for carts and orders. Nothing here changes data.

Who may see what (blueprint C.5, G.11):

* A buyer's order is found only together with the buyer's own id.
* A seller order is found only together with the seller's id, and shows only
  that seller's lines: never the other sellers in the same checkout.
* Buyer and seller see each other's phone number only after the seller
  confirms, and not once the order ended undelivered.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from markx.billing import founding
from markx.catalog import selectors as catalog_selectors
from markx.catalog.models import ProductTranslation
from markx.core import settings_store, shell
from markx.core.codes import order_codes_meant
from markx.core.errors import NotFound
from markx.core.money import Money
from markx.delivery import places, ways
from markx.delivery.models import (
    MAX_HANDOVER_ATTEMPTS,
    DeliveryMode,
    Shipment,
    ShipmentStatus,
    TrackingEvent,
)
from markx.images import gate_photos
from markx.images.selectors import thumbnails_of_choices
from markx.offers import family
from markx.orders import digital, last_days, notice, paying, received, service, settling, talk
from markx.orders.models import (
    Cart,
    DigitalPayment,
    Order,
    OrderItem,
    OrderStatusEvent,
    PhoneConfirmation,
    ReceivedAnswer,
    ReceivedDecision,
    ReceivedQuestion,
    SellerOrder,
    SellerOrderStatus,
)
from markx.orders.status import (
    AWAITING_HANDOVER,
    OPEN,
    contact_visible,
    derive_order_status,
    may_be_confirmed_by_phone,
)
from markx.payments.fees import seller_order_fee
from markx.payments.models import CommissionRule, FeeCharge, PaymentIntent
from markx.saying_no import refusals
from markx.sellers import buyer_payments, opening
from markx.sellers.models import Seller, SellerStatus, Store
from markx.trust.models import (
    CaseStage,
    CaseStatus,
    DisputeCase,
    DisputeItem,
    DisputeMessage,
    Way,
)

# As on the product page: in stock or not, never a competitor-readable count.
PUBLIC_STOCK_CAP = 5
_BUYER_MAY_CANCEL = ("placed", "confirmed")
_PAID_BY_PHONE = (
    SellerOrderStatus.OUT_FOR_DELIVERY, SellerOrderStatus.DELIVERED, SellerOrderStatus.COMPLETED,
)  # fmt: skip
# What the guest's cancel allows (F-28, D-109), from the rule itself.
_GUEST_MAY_CANCEL = frozenset(status.value for status in service.GUEST_MAY_CANCEL_FROM)


def _names(db: Session, product_ids: set[uuid.UUID], language: str) -> dict[uuid.UUID, str]:
    names: dict[uuid.UUID, dict[str, str]] = {}
    if product_ids:
        for t in db.scalars(
            select(ProductTranslation).where(ProductTranslation.product_id.in_(product_ids))
        ):
            names.setdefault(t.product_id, {})[t.language] = t.name
    other = "en" if language == "am" else "am"
    return {pid: by.get(language) or by.get(other) or "" for pid, by in names.items()}


# -- the cart ------------------------------------------------------------------------


def cart_view(
    db: Session, cart: Cart | None, language: str, *, zone_code: str | None,
    who: refusals.Buyer | None = None,
) -> dict[str, Any]:  # fmt: skip
    """The cart, re-checked against live prices and stock (blueprint D.10).

    Each line says what changed since the buyer last looked: a new price, or a
    reason it cannot be ordered. With a zone, each store's group lists the
    delivery methods and fees to that zone.
    """
    place = ways.place_of(db, zone_code) if zone_code is not None else None
    lines = service.load_lines(db, cart.id, who=who) if cart is not None else []
    names = _names(db, {line.product.id for line in lines}, language)
    labels = catalog_selectors.variant_labels(db, (line.product for line in lines), language)
    thumbs = thumbnails_of_choices(db, [line.variant.id for line in lines])
    min_level = service._min_level(db)
    shops = {line.seller.id for line in lines}
    there = ways.of_shops(db, place, shops) if place is not None else {}
    sends, towns = ways.sends(db, shops), places.of_shops(db, sorted(shops))

    openings = opening.openings(db, shops)

    groups, items_total, has_changes, orderable = [], Money.zero(), False, bool(lines)
    # Digital items (D-115) are ordered on their own; a cart that mixes them
    # (two carts merged at sign-in) says so on its digital lines.
    digital_lines = sum(1 for line in lines if line.offer.digital_delivery is not None)
    mixed = 0 < digital_lines < len(lines)
    for group in service.group_by_seller(lines):
        group_total, items = Money.zero(), []
        stops = service.stops_delivery(group, there.get(group[0].seller.id, []))
        beyond = service.beyond_the_most(group)
        for line in group:
            problem = service.line_problem(line, min_level)
            # Made to order (D-114): no stock is kept, and the shop needs the
            # buyer's words.
            made_to_order = line.offer.made_to_order_days is not None
            digital = line.offer.digital_delivery is not None
            if digital and not shell.sells_digital():
                # In the app and inside Telegram (D-204): it stays in the cart for the site, and says so.
                problem = "digital_not_here"
            elif problem is None and digital:
                problem = "cart_mixes_digital" if mixed else None
            elif problem is None and made_to_order:
                problem = "buyer_note_required" if service.missing_note(line) else None
            elif problem is None and line.available == 0:
                problem = "out_of_stock"
            elif problem is None and line.available < line.item.quantity:
                problem = "not_enough_stock"
            if problem is None and line.offer.id in beyond:
                problem = "most_per_order"
            price_changed = line.costs_otherwise
            has_changes = has_changes or price_changed
            orderable = orderable and problem is None
            group_total += line.total
            items.append(
                {
                    "offer_id": line.offer.id,
                    "product_slug": line.product.slug,
                    "product_name": names.get(line.product.id, ""),
                    "thumb_url": thumbs.get(line.variant.id),
                    "variant_id": line.variant.id,
                    "variant_attributes": line.variant.attribute_values,
                    "variant_label": labels.get(line.variant.id, ""),
                    "condition": line.offer.condition,
                    "warranty_months": line.offer.warranty_months,
                    "quantity": line.item.quantity,
                    "unit": line.product.unit,
                    "price_santim": line.offer.price_santim,
                    "price_seen_santim": line.item.price_seen_santim,
                    "unit_seen": line.item.unit_seen,
                    "price_changed": price_changed,
                    "line_total_santim": line.total.amount,
                    # How many there are is said only to whoever wants more (D-215): they order what
                    # the shop has.
                    "available": PUBLIC_STOCK_CAP
                    if line.offer.unstocked
                    else line.available
                    if problem == "not_enough_stock"
                    else min(line.available, PUBLIC_STOCK_CAP),
                    "most_per_order": line.offer.most_per_order,
                    "made_to_order_days": line.offer.made_to_order_days,
                    "note": line.item.note,
                    "digital_delivery": line.offer.digital_delivery,
                    "problem": problem,
                    "stops_delivery": line.offer.id in stops,
                }
            )
        items_total += group_total
        store, seller = group[0].store, group[0].seller
        groups.append(
            {
                "store_slug": store.slug,
                "store_name": store.name,
                "seller_verification_level": seller.verification_level,
                "items_total_santim": group_total.amount,
                "opening": openings[seller.id],
                "town_name_am": towns[seller.id]["town_name_am"],
                "town_name_en": towns[seller.id]["town_name_en"],
                "delivery_options": [
                    {
                        "method": option.method.value,
                        "fee_santim": option.fee.amount,
                        "promised_hours": option.promised_hours,
                        "to_other_town": option.to_other_town,
                    }
                    for option in (
                        [service.DIGITAL_DELIVERY]
                        if all(line.offer.digital_delivery is not None for line in group)
                        else service.delivery_options(
                            group, there.get(seller.id, []), sends[seller.id]
                        )
                    )
                ]
                if place is not None or digital_lines == len(lines)
                else None,
                "can_collect": all(sends[seller.id].collected(line.offer) for line in group),
                "items": items,
            }
        )
    return {
        "line_count": len(lines),
        "items_total_santim": items_total.amount,
        "currency": "ETB",
        "has_price_changes": has_changes,
        "can_check_out": orderable and not has_changes,
        "zone_code": place.zone.code if place is not None else None,
        "is_digital": bool(lines) and digital_lines == len(lines),
        "groups": groups,
    }


def quote_out(db: Session, quote: service.Quote, language: str, *, guest: bool) -> dict[str, Any]:
    """The review step, with the notice the buyer reads before placing the
    order (C-27, D-110): the same goods and figures the order is placed with."""
    products = [line.product for line in quote.lines]
    names = _names(db, {product.id for product in products}, language)
    labels = catalog_selectors.variant_labels(db, products, language)
    openings = opening.openings(db, {group.seller.id for group in quote.groups})
    towns = places.of_shops(db, [group.seller.id for group in quote.groups])
    return {
        "items_total_santim": quote.items_total.amount,
        "delivery_total_santim": quote.delivery_total.amount,
        "grand_total_santim": quote.grand_total.amount,
        "currency": "ETB",
        "zone_code": quote.zone.code if quote.zone is not None else None,
        "is_digital": quote.is_digital,
        "cash_possible": not quote.is_digital and not quote.by_transport,
        "price_changes": quote.price_changes,
        "groups": [
            {
                "store_slug": group.store.slug,
                "store_name": group.store.name,
                # The review step shows who the buyer is buying from (C-27).
                "seller_legal_name": group.seller.legal_name,
                "shop_address": group.seller.shop_address,
                "return_policy": group.store.return_policy,
                "opening": openings[group.seller.id],
                "delivery_method": group.delivery.method.value,
                "delivery_fee_santim": group.delivery.fee.amount,
                "promised_hours": group.delivery.promised_hours,
                "to_other_town": group.delivery.to_other_town,
                "town_name_am": towns[group.seller.id]["town_name_am"],
                "town_name_en": towns[group.seller.id]["town_name_en"],
                "items": [
                    {
                        "offer_id": line.offer.id,
                        "product_name": names.get(line.product.id, ""),
                        "variant_label": labels.get(line.variant.id, ""),
                        "quantity": line.item.quantity,
                        "unit": line.product.unit,
                        "made_to_order_days": line.offer.made_to_order_days,
                        "note": line.item.note,
                    }
                    for line in group.lines
                ],
                "items_total_santim": group.items_total.amount,
                "total_santim": group.total.amount,
            }
            for group in quote.groups
        ],
        "notice": notice.order_notice(
            db,
            [group.seller.legal_name for group in quote.groups],
            language,
            guest=guest,
            digital=quote.is_digital,
        ),
    }


# -- orders: shared pieces -------------------------------------------------------------


def _items(db: Session, seller_order_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[OrderItem]]:
    by_order: dict[uuid.UUID, list[OrderItem]] = {}
    if seller_order_ids:
        for item in db.scalars(
            select(OrderItem)
            .where(OrderItem.seller_order_id.in_(seller_order_ids))
            .order_by(OrderItem.id)
        ):
            by_order.setdefault(item.seller_order_id, []).append(item)
    return by_order


def _events(
    db: Session, seller_order_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[dict[str, Any]]]:
    by_order: dict[uuid.UUID, list[dict[str, Any]]] = {}
    if seller_order_ids:
        for event in db.scalars(
            select(OrderStatusEvent)
            .where(OrderStatusEvent.seller_order_id.in_(seller_order_ids))
            .order_by(OrderStatusEvent.occurred_at, OrderStatusEvent.id)
        ):
            # Who did it by role, never which person: the other side of an
            # order does not learn a staff or team member's identity.
            by_order.setdefault(event.seller_order_id, []).append(
                {
                    "from_status": event.from_status,
                    "to_status": event.to_status,
                    "actor_type": event.actor_type,
                    "reason": event.reason,
                    "occurred_at": event.occurred_at,
                }
            )
    return by_order


def _reversed_fees(db: Session, seller_order_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    """The completed parts whose fee staff took back (D-116)."""
    if not seller_order_ids:
        return set()
    return set(
        db.scalars(
            select(FeeCharge.seller_order_id).where(
                FeeCharge.seller_order_id.in_(seller_order_ids), FeeCharge.reversed_at.is_not(None)
            )
        )
    )


def _free_sales(db: Session, seller_order_ids: list[uuid.UUID]) -> dict[uuid.UUID, datetime]:
    """The completed parts that cost nothing because they completed in their
    shop's free founding months, with the moment those months end (D-117)."""
    if not seller_order_ids:
        return {}
    rows = db.execute(
        select(FeeCharge.seller_order_id, CommissionRule.valid_to)
        .join(CommissionRule, CommissionRule.id == FeeCharge.free_rule_id)
        .where(FeeCharge.seller_order_id.in_(seller_order_ids))
    ).all()
    return {seller_order_id: ends for seller_order_id, ends in rows if ends is not None}


# Parts that ended without the sale standing cost the shop nothing (D-116).
_NO_FEE = frozenset(
    {
        SellerOrderStatus.DECLINED,
        SellerOrderStatus.EXPIRED,
        SellerOrderStatus.CANCELLED,
        SellerOrderStatus.RETURNED,
        SellerOrderStatus.REFUNDED,
    }
)


def _fee_status(seller_order: SellerOrder, reversed_fee: bool, sold_after_all: bool) -> str:
    """`estimate` until the part completes, then `charged` (or `reversed` once
    staff took it back); `none` for a part that ended any other way, unless
    staff decided that it was delivered (`sold_after_all`, D-134)."""
    if sold_after_all:
        return "reversed" if reversed_fee else "charged"
    if seller_order.status in _NO_FEE:
        return "none"
    if seller_order.completed_at is not None:
        return "reversed" if reversed_fee else "charged"
    return "estimate"


def _problems(
    db: Session, seller_order_ids: list[uuid.UUID], language: str, *, for_shop: bool = False
) -> dict[uuid.UUID, dict[str, Any]]:
    """The problem reported on each seller order, if any, with what each side
    wrote (D.17) and how they settle it (D-176). Authors by role, never by person. `for_shop`: with
    what only its own page needs."""
    by_order: dict[uuid.UUID, dict[str, Any]] = {}
    if not seller_order_ids:
        return by_order
    by_case: dict[uuid.UUID, dict[str, Any]] = {}
    for case, total, shipment in db.execute(
        select(DisputeCase, SellerOrder.total_santim, Shipment)
        .join(SellerOrder, SellerOrder.id == DisputeCase.seller_order_id)
        .outerjoin(Shipment, Shipment.seller_order_id == SellerOrder.id)
        .where(DisputeCase.seller_order_id.in_(seller_order_ids))
    ).all():
        out = {
            "problem_type": case.problem_type,
            "description": case.description,
            "status": case.status,
            "opened_at": case.created_at,
            "decision_due_at": case.decision_due_at,
            "decision": case.decision,
            "decision_reason": case.decision_reason,
            "resolved_at": case.resolved_at,
            "messages": [],
            "stage": case.stage,
            "wish": case.wish,
            "goods": [],
            "instead": [],
            "answer_due_at": case.answer_due_at,
            "offer": {
                "number": case.offer_number,
                "way": case.way,
                "amount_santim": total if case.way == Way.ALL_BACK else case.amount_santim,
                "goods_back": case.goods_back,
                "reason": case.way_reason,
                "offered_at": case.offered_at,
            }
            if case.way is not None
            else None,
            "settled_by": case.settled_by,
            "settled_at": case.settled_at,
            "do_by": case.do_by,
            "said_done_at": case.said_done_at,
            "silent_at": settling.silent_at(case, shipment),
            "done_by": case.done_by,
            "staff_why": case.staff_why,
            "shop_answer": {
                "number": case.offer_number,
                "way": case.shop_way,
                "amount_santim": total
                if case.shop_way == Way.ALL_BACK
                else case.shop_amount_santim,
                "goods_back": case.shop_goods_back,
                "reason": case.shop_reason,
                "offered_at": case.offered_at,
            }
            if case.shop_way is not None
            else None,
        }
        if for_shop:
            open_to_it = case.stage in (CaseStage.SHOP, CaseStage.BUYER)
            out["piece_left"] = settling.another_piece_is_there(db, case) if open_to_it else None
            part = db.get(SellerOrder, case.seller_order_id)
            assert part is not None
            out["goods_to_look_at"] = settling.goods_may_be_back(db, part, case)
        by_order[case.seller_order_id] = by_case[case.id] = out
    if by_case:
        wrong = db.execute(
            select(DisputeItem, OrderItem.offer_id)
            .join(OrderItem, OrderItem.id == DisputeItem.order_item_id)
            .where(DisputeItem.case_id.in_(list(by_case)))
            .order_by(DisputeItem.order_item_id)
        ).all()
        sizes = settling.sizes_of(db, [offer for _, offer in wrong], language) if for_shop else {}
        for one, offer_id in wrong:
            by_case[one.case_id]["goods"].append(
                {
                    "order_item_id": one.order_item_id,
                    "quantity": one.quantity,
                }
            )
            if one.other_offer_id or sizes.get(offer_id):
                by_case[one.case_id]["instead"].append(
                    {
                        "order_item_id": one.order_item_id,
                        "other_offer_id": one.other_offer_id,
                        "other_label": family.called(one.other_choice, language),
                        "sizes": sizes.get(offer_id, []),
                    }
                )
        for message in db.scalars(
            select(DisputeMessage)
            .where(DisputeMessage.case_id.in_(list(by_case)))
            .order_by(DisputeMessage.created_at, DisputeMessage.id)
        ):
            by_case[message.case_id]["messages"].append(
                {
                    "author_type": message.author_type,
                    "body": message.body,
                    "created_at": message.created_at,
                }
            )
    return by_order


def _thumbs(db: Session, items: dict[uuid.UUID, list[OrderItem]]) -> dict[uuid.UUID, str]:
    """The photo of what was ordered, in its colour, as a thumbnail link (D-113, D-209)."""
    return thumbnails_of_choices(db, [i.variant_id for group in items.values() for i in group])


def _item_out(item: OrderItem, language: str, thumbs: dict[uuid.UUID, str]) -> dict[str, Any]:
    other = "en" if language == "am" else "am"
    return {
        "id": item.id,
        "offer_id": item.offer_id,
        "title": getattr(item, f"title_{language}") or getattr(item, f"title_{other}"),
        "thumb_url": thumbs.get(item.variant_id),
        "variant_label": getattr(item, f"variant_label_{language}")
        or getattr(item, f"variant_label_{other}"),
        "condition": item.condition,
        "warranty_months": item.warranty_months,
        "unit_price_santim": item.unit_price_santim,
        "quantity": item.quantity,
        "unit": item.unit,
        "line_total_santim": item.line_total_santim,
        # Made to order (D-114): the buyer's words and the days the shop gave.
        "made_to_order_days": item.made_to_order_days,
        "buyer_note": item.buyer_note,
        # A digital item (D-115): how it reaches the buyer, and when released.
        "digital_delivery": item.digital_delivery,
        "digital_released_at": item.digital_released_at,
    }


def _shipments(db: Session, ids: list[uuid.UUID]) -> dict[uuid.UUID, Shipment]:
    if not ids:
        return {}
    return {
        s.seller_order_id: s
        for s in db.scalars(select(Shipment).where(Shipment.seller_order_id.in_(ids)))
    }


def _tracking(
    db: Session, shipments: dict[uuid.UUID, Shipment]
) -> dict[uuid.UUID, list[dict[str, Any]]]:
    by_shipment: dict[uuid.UUID, list[dict[str, Any]]] = {}
    if shipments:
        for event in db.scalars(
            select(TrackingEvent)
            .where(TrackingEvent.shipment_id.in_([s.id for s in shipments.values()]))
            .order_by(TrackingEvent.occurred_at, TrackingEvent.id)
        ):
            by_shipment.setdefault(event.shipment_id, []).append(
                {
                    "status": event.status,
                    "note": event.note,
                    "source": event.source,
                    "occurred_at": event.occurred_at,
                }
            )
    return by_shipment


def _name_the_riders(
    db: Session,
    events: dict[uuid.UUID, list[dict[str, Any]]],
    shipments: dict[uuid.UUID, Shipment],
) -> None:
    """With whom the parcel went out each time (D-164), written beside "On its way" in the
    history that the shop and staff read. The buyer's never says it."""
    went: dict[uuid.UUID, list[tuple[str | None, str | None]]] = {}
    for shipment_id, name, phone in db.execute(
        select(
            TrackingEvent.shipment_id,
            func.coalesce(TrackingEvent.rider_name, TrackingEvent.courier_name),
            func.coalesce(TrackingEvent.rider_phone, TrackingEvent.courier_phone),
        )
        .where(
            TrackingEvent.shipment_id.in_([shipment.id for shipment in shipments.values()]),
            TrackingEvent.status == ShipmentStatus.OUT_FOR_DELIVERY,
        )
        .order_by(TrackingEvent.occurred_at, TrackingEvent.id)
    ):
        went.setdefault(shipment_id, []).append((name, phone))
    for part_id, shipment in shipments.items():
        riders = went.get(shipment.id, [])
        if riders and riders[-1] == (None, None):
            # It went out before the history kept this: the last one stands on the parcel.
            riders[-1] = (
                shipment.rider_name or shipment.courier_name,
                shipment.rider_phone or shipment.courier_phone,
            )
        sent = [e for e in events.get(part_id, []) if e["to_status"] == "out_for_delivery"]
        for event, (who, number) in zip(reversed(sent), reversed(riders), strict=False):
            event["rider_name"], event["rider_phone"] = who, number


def _shipment_out(
    shipment: Shipment, events: list[dict[str, Any]], *, show_rider: bool
) -> dict[str, Any]:
    return {
        "status": shipment.status,
        "method": shipment.mode,
        "promised_hours": shipment.promised_hours,
        "rider_name": shipment.rider_name if show_rider else None,
        "rider_phone": shipment.rider_phone if show_rider else None,
        "to_other_town": shipment.to_other_town,
        "courier_name": shipment.courier_name if show_rider else None,
        "courier_phone": shipment.courier_phone if show_rider else None,
        "arrives_on": shipment.arrives_on if show_rider else None,
        "dispatched_at": shipment.dispatched_at,
        "delivered_at": shipment.delivered_at,
        "failure_reason": shipment.failure_reason,
        "events": events,
    }


def _intents(db: Session, ids: list[uuid.UUID]) -> dict[uuid.UUID, PaymentIntent]:
    if not ids:
        return {}
    intents: dict[uuid.UUID, PaymentIntent] = {}
    for intent in db.scalars(
        select(PaymentIntent)
        .where(PaymentIntent.seller_order_id.in_(ids))
        .order_by(PaymentIntent.created_at)
    ):
        intents[intent.seller_order_id] = intent
    return intents


# -- orders: the buyer -----------------------------------------------------------------


def _buyer_order_out(
    db: Session,
    order: Order,
    language: str,
    *,
    reveal_digital: bool = False,
    for_staff: bool = False,
) -> dict[str, Any]:
    """The order as its buyer sees it. `reveal_digital` only on the signed-in
    buyer's own order page (D-115): a released licence key, and whether a
    download link may be asked for."""
    rows = db.execute(
        select(SellerOrder, Seller, Store)
        .join(Seller, Seller.id == SellerOrder.seller_id)
        .join(Store, Store.seller_id == Seller.id)
        .where(SellerOrder.order_id == order.id)
        .order_by(SellerOrder.id)
    ).all()
    ids = [seller_order.id for seller_order, _, _ in rows]
    items, events = _items(db, ids), _events(db, ids)
    thumbs = _thumbs(db, items)
    shipments, intents = _shipments(db, ids), _intents(db, ids)
    tracking = _tracking(db, shipments)
    if for_staff:
        _name_the_riders(db, events, shipments)
    problems = _problems(db, ids, language, for_shop=for_staff)
    now = datetime.now(UTC)
    # Where the buyer pays, and what they said of it (D-132): in full only on
    # the signed-in buyer's own order page, never on the tracking link.
    payments = (
        paying.views(
            db,
            [part for part, _, _ in rows],
            now=now,
            reader=paying.Reader.BUYER if reveal_digital else paying.Reader.STAFF,
        )
        if order.is_digital and (reveal_digital or for_staff)
        else {}
    )
    asked, talks = _asked_and_said(db, [part for part, _, _ in rows])
    openings = opening.openings(
        db,
        {
            seller.id
            for part, seller, _ in rows
            if part.status == SellerOrderStatus.PLACED or _picked_up(part, shipments[part.id])
        },
        now,
    )
    towns = places.of_shops(db, [seller.id for _, seller, _ in rows])
    ends = last_days.last_days_of(db, [part for part, _, _ in rows])
    late = last_days.late_ones(db, [part for part, _, _ in rows], now)
    # Which size would fit instead (D-209): asked only where a problem can be reported.
    sizes = settling.sizes_of(
        db,
        [
            item.offer_id
            for part, _, _ in rows
            if part.status == SellerOrderStatus.DELIVERED
            for item in items.get(part.id, [])
        ],
        language,
    )
    seller_orders = []
    for seller_order, seller, store in rows:
        shipment, intent = shipments[seller_order.id], intents[seller_order.id]
        shows_contact = contact_visible(seller_order.status, seller_order.confirmed_at is not None)
        awaiting_handover = seller_order.status in AWAITING_HANDOVER
        seller_orders.append(
            {
                "id": seller_order.id,
                "store_slug": store.slug,
                "store_name": store.name,
                "status": seller_order.status,
                "items_total_santim": seller_order.items_total_santim,
                "delivery_fee_santim": seller_order.delivery_fee_santim,
                "total_santim": seller_order.total_santim,
                "response_deadline": seller_order.response_deadline,
                "opening": openings.get(seller.id)
                if seller_order.status == SellerOrderStatus.PLACED
                else None,
                "confirmed_at": seller_order.confirmed_at,
                "ready_by": seller_order.ready_by,
                "closed_reason": seller_order.closed_reason,
                "delivery_method": shipment.mode,
                "promised_hours": shipment.promised_hours,
                "payment_method": intent.method,
                "payment_reference": intent.reference,
                "ready_at": seller_order.ready_at,
                "delivered_at": seller_order.delivered_at,
                "completed_at": seller_order.completed_at,
                "problem_window_ends_at": seller_order.problem_window_ends_at,
                "paid_method": seller_order.paid_method,
                "paid_at": seller_order.paid_at,
                "given_back_santim": seller_order.given_back_santim,
                # Not once a payment is recorded: staff settle that (D-086).
                "can_cancel": (seller_order.status in _BUYER_MAY_CANCEL or seller_order.id in late)
                and seller_order.paid_at is None,
                "last_day": ends.get(seller_order.id),
                "is_late": seller_order.id in late,
                "can_confirm_received": seller_order.status == "delivered",
                "can_report_problem": seller_order.status == "delivered"
                and seller_order.problem_window_ends_at is not None
                and now < seller_order.problem_window_ends_at,
                "problem": problems.get(seller_order.id),
                "digital_payment": payments.get(seller_order.id),
                "pay_to": None if for_staff else _pay_to(db, seller_order, seller, shipment),
                "town_name_am": towns[seller.id]["town_name_am"],
                "town_name_en": towns[seller.id]["town_name_en"],
                "pick_up": {
                    "address": seller.shop_address,
                    "latitude": seller.shop_latitude,
                    "longitude": seller.shop_longitude,
                    **{key: towns[seller.id][key] for key in ("town_name_am", "town_name_en")},
                    "opening": openings.get(seller.id),
                    "week": store.week_hours,
                    "working_hours": store.working_hours if store.hours_said_at is None else "",
                }
                if _picked_up(seller_order, shipment)
                else None,
                "received": asked.get(seller_order.id),
                "conversation": talks.get(seller_order.id),
                # Only while a handover is awaited, and only to the signed-in
                # buyer or by a guest order's own link (D-108).
                "handover_code": service.handover_code(shipment) if awaiting_handover else None,
                "shipment": _shipment_out(
                    shipment,
                    tracking.get(shipment.id, []),
                    # Staff read how the goods went, whatever became of them (D-187).
                    show_rider=for_staff or (shows_contact and shipment.dispatched_at is not None),
                ),
                "seller_contact": {
                    "phone": seller.contact_phone,
                    "shop_address": seller.shop_address,
                }
                if shows_contact
                else None,
                "items": [
                    item
                    | {
                        "sizes": [
                            one | {"available": min(one["available"], PUBLIC_STOCK_CAP)}
                            for one in sizes.get(item["offer_id"], [])
                        ]
                    }
                    for item in _buyer_items(
                        db,
                        items.get(seller_order.id, []),
                        seller_order,
                        language,
                        thumbs,
                        reveal_digital=reveal_digital and order.is_digital,
                    )
                ],
                "events": events.get(seller_order.id, []),
            }
        )
    return {
        "id": order.id,
        "code": order.code,
        "status": derive_order_status(str(so["status"]) for so in seller_orders),
        "created_at": order.created_at,
        "tracking_path": service.issue_tracking_link(order).path,
        "is_guest": order.buyer_user_id is None,
        "payment_mode": order.payment_mode,
        "currency": order.currency,
        "items_total_santim": order.items_total_santim,
        "delivery_total_santim": order.delivery_total_santim,
        "grand_total_santim": order.grand_total_santim,
        "address": order.address_snapshot,
        "is_digital": order.is_digital,
        "seller_orders": seller_orders,
    }


def _picked_up(part: SellerOrder, shipment: Shipment) -> bool:
    """The buyer comes for it: accepted, and not handed over yet."""
    return shipment.mode == DeliveryMode.SHOP_COLLECTION and part.status in (
        SellerOrderStatus.CONFIRMED,
        SellerOrderStatus.READY,
    )


def _pay_to(
    db: Session, part: SellerOrder, seller: Seller, shipment: Shipment
) -> dict[str, Any] | None:
    """Where the buyer pays for goods that a bus brought (D-180), which nobody takes cash for: from
    when they are on their way until a payment is written down. As the shop has it now, and not
    while MarkX has suspended it."""
    if (
        shipment.mode != DeliveryMode.TRANSPORT
        or part.status not in _PAID_BY_PHONE
        or part.paid_at is not None
        or seller.status != SellerStatus.ACTIVE
    ):
        return None
    account = buyer_payments.current(db, seller)
    if account is None or buyer_payments.is_gone(account):
        return None
    return {
        "kind": account.kind,
        "bank_name": account.bank_name,
        "account_name": account.account_name,
        "account_number": buyer_payments.number_of(account),
        "account_last4": account.account_last4,
    }


def _buyer_items(
    db: Session,
    items: list[OrderItem],
    seller_order: SellerOrder,
    language: str,
    thumbs: dict[uuid.UUID, str],
    *,
    reveal_digital: bool,
) -> list[dict[str, Any]]:
    out = [_item_out(item, language, thumbs) for item in items]
    if reveal_digital:
        extra = digital.buyer_item_fields(db, items, seller_order)
        for row in out:
            row.update(extra.get(row["id"], {}))
    return out


def buyer_order(db: Session, user_id: uuid.UUID, order_id: uuid.UUID, language: str) -> Any:
    order = db.scalar(select(Order).where(Order.id == order_id, Order.buyer_user_id == user_id))
    if order is None:
        # The same answer for another buyer's order and one that does not exist.
        raise NotFound("order_not_found", "That order was not found.")
    return _buyer_order_out(db, order, language, reveal_digital=True)


def buyer_alternatives(
    db: Session, user_id: uuid.UUID, order_id: uuid.UUID, seller_order_id: uuid.UUID
) -> list[dict[str, Any]]:
    """The next-best offer for each line of a part its seller declined or let
    expire (C-26), read live. Nothing for a part in any other state."""
    row = db.execute(
        select(SellerOrder, Order)
        .join(Order, Order.id == SellerOrder.order_id)
        .where(
            SellerOrder.id == seller_order_id,
            Order.id == order_id,
            Order.buyer_user_id == user_id,
        )
    ).first()
    if row is None:
        raise NotFound("order_not_found", "That order was not found.")
    seller_order, order = row
    if seller_order.status not in ("declined", "expired"):
        return []
    return service.next_best_offers(db, seller_order, order)


def _to_receive() -> ColumnElement[bool]:
    """An order the buyer still waits for: a part of it has not ended. A part
    that was handed over counts until the buyer says the goods are right (or
    the time for a problem runs out), and one with an open problem until it is
    decided (PROVISIONAL P-124-1, D-124)."""
    return (
        select(SellerOrder.id)
        .where(SellerOrder.order_id == Order.id, SellerOrder.status.in_(OPEN))
        .exists()
    )


def buyer_orders(
    db: Session,
    user_id: uuid.UUID,
    language: str,
    *,
    before: uuid.UUID | None,
    limit: int,
    to_receive: bool = False,
) -> list[dict[str, Any]]:
    """Newest first. Keys are time-ordered, so the last id of a page is the
    cursor for the next (blueprint F.5)."""
    query = (
        select(Order).where(Order.buyer_user_id == user_id).order_by(Order.id.desc()).limit(limit)
    )
    if before is not None:
        query = query.where(Order.id < before)
    if to_receive:
        query = query.where(_to_receive())
    return [_buyer_order_out(db, order, language) for order in db.scalars(query)]


def orders_to_receive(db: Session, user_id: uuid.UUID) -> int:
    """How many of the buyer's orders `buyer_orders` lists as to receive."""
    query = select(func.count()).select_from(Order)
    return db.scalar(query.where(Order.buyer_user_id == user_id, _to_receive())) or 0


# -- orders: the seller ----------------------------------------------------------------


# While the shop can still call before it packs, or before it sends (D-208).
NUMBER_MATTERS = frozenset(
    {
        SellerOrderStatus.PLACED,
        SellerOrderStatus.CONFIRMED,
        SellerOrderStatus.PAID,
        SellerOrderStatus.READY,
    }
)


def _seller_order_out(
    order: Order,
    seller_order: SellerOrder,
    items: list[OrderItem],
    events: list[dict[str, Any]],
    shipment: Shipment,
    tracking: list[dict[str, Any]],
    intent: PaymentIntent,
    language: str,
    *,
    may_see_contact: bool,
    problem: dict[str, Any] | None,
    thumbs: dict[uuid.UUID, str],
    reversed_fee: bool = False,
    free_now: CommissionRule | None = None,
    free_sale_until: datetime | None = None,
    digital_payment: dict[str, Any] | None = None,
    where_to_pay_missing: bool = False,
    asked: dict[str, Any] | None = None,
    conversation: dict[str, Any] | None = None,
    last_day: date | None = None,
    is_late: bool = False,
) -> dict[str, Any]:
    # One that was still open goes on as every delivered order (D-134).
    sold_after_all = (
        asked is not None
        and asked["decision"] == ReceivedDecision.DELIVERED
        and seller_order.status in (SellerOrderStatus.RETURNED, SellerOrderStatus.CANCELLED)
    )
    address: dict[str, Any] = order.address_snapshot
    # The same calculation as at completion, each rule's cap included (D-099).
    fee = seller_order_fee(service.fee_lines(items)).amount
    fee_status = _fee_status(seller_order, reversed_fee, sold_after_all)
    # D-117 (F-34): in its free founding months the shop sees a fee of 0 and
    # the moment its free months end; a sale completed after that pays the
    # fee copied onto its lines, which is shown beside it. A completed sale
    # that was free says until when the free months ran.
    estimate, free_until, after_free = fee.amount, None, None
    if fee_status == "estimate" and free_now is not None:
        estimate, free_until, after_free = 0, free_now.valid_to, fee.amount
    elif fee_status in ("charged", "reversed"):
        free_until = free_sale_until
    shows_contact = may_see_contact and contact_visible(
        seller_order.status, seller_order.confirmed_at is not None
    )
    return {
        "id": seller_order.id,
        "order_code": order.code,
        "status": seller_order.status,
        "placed_at": seller_order.created_at,
        "response_deadline": seller_order.response_deadline,
        "confirmed_at": seller_order.confirmed_at,
        "ready_by": seller_order.ready_by,
        # A part with an item made to order is confirmed with a ready day (D-114).
        # Until which day it is kept, and whether it should be on its way by now (D-184).
        "last_day": last_day,
        "is_late": is_late,
        "needs_ready_by": any(item.made_to_order_days is not None for item in items),
        "closed_reason": seller_order.closed_reason,
        "items_total_santim": seller_order.items_total_santim,
        "delivery_fee_santim": seller_order.delivery_fee_santim,
        "total_santim": seller_order.total_santim,
        # Shown in birr before the seller confirms (blueprint D.19).
        "estimated_fee_santim": estimate,
        "fee_santim": seller_order.commission_santim
        if seller_order.completed_at or sold_after_all
        else None,
        # D-116: the rate and cap copied onto the lines at placement, and
        # where the fee stands (estimate, charged, reversed, none).
        "fee_rate_bps": max((item.commission_bps for item in items), default=0),
        "fee_cap_santim": next(
            (i.commission_cap_santim for i in items if i.commission_cap_santim is not None), None
        ),
        "fee_status": fee_status,
        "fee_free_until": free_until,
        "fee_after_free_santim": after_free,
        "delivery_method": shipment.mode,
        "promised_hours": shipment.promised_hours,
        "payment_method": intent.method,
        "payment_reference": intent.reference,
        "ready_at": seller_order.ready_at,
        "delivered_at": seller_order.delivered_at,
        "completed_at": seller_order.completed_at,
        "problem_window_ends_at": seller_order.problem_window_ends_at,
        "paid_method": seller_order.paid_method,
        "paid_at": seller_order.paid_at,
        "given_back_santim": seller_order.given_back_santim,
        "handover_attempts_left": MAX_HANDOVER_ATTEMPTS - shipment.handover_attempts,
        # The buyer's gate photo, only while this shop delivers it to the door
        # (C-08; D-107); the link comes from `.../orders/{id}/gate-photo`.
        "has_gate_photo": shows_contact and gate_photos.visible_to_shop(seller_order, order, shipment),
        "problem": problem,
        "digital_payment": digital_payment,
        "where_to_pay_missing": order.is_digital
        and seller_order.status == "placed"
        and where_to_pay_missing,
        # What the buyer says of an order the shop calls failed, what staff
        # decided, and what is written about it (D-134).
        "received": asked,
        "conversation": conversation,
        # The seller's own rider: always shown to the seller.
        "shipment": _shipment_out(shipment, tracking, show_rider=True),
        # Enough to decide whether the order can be delivered, and no more.
        "delivery_area": {
            key: address.get(key)
            for key in (
                "zone_code", "zone_name_am", "zone_name_en", "area_name_am", "area_name_en",
                "town_name_am", "town_name_en", "region_name_am", "region_name_en",
            )
        }
        # Null where everything is picked up (D-187).
        | {"town_has_areas": address.get("town_has_areas") is not False},
        # D-208: a wrong number costs the shop a way, so it is said until the parcel goes out.
        "number_unconfirmed": order.number_confirmed is False
        and seller_order.status in NUMBER_MATTERS,
        "buyer": {
            key: address.get(key)
            for key in (
                "recipient_name", "phone", "phone2", "landmark", "latitude", "longitude",
                "driver_notes",
            )
        }
        if shows_contact
        else None,
        "items": [_item_out(item, language, thumbs) for item in items],
        "events": events,
    }  # fmt: skip


def _asked_and_said(
    db: Session, parts: list[SellerOrder]
) -> tuple[dict[uuid.UUID, dict[str, Any]], dict[uuid.UUID, dict[str, Any]]]:
    """D-134: "Did you get this order?" with what came of it, and what staff and
    both sides wrote."""
    now = datetime.now(UTC)
    return received.views(db, parts, now=now), talk.views(db, parts, now=now)


def _digital_payments(
    db: Session, seller_id: uuid.UUID, rows: Iterable[Any]
) -> tuple[dict[uuid.UUID, dict[str, Any]], bool]:
    """For the shop's own pages (D-132): what the buyers of its digital parts
    said of paying, and whether the shop has yet to write where they pay."""
    parts = [part for part, order in rows if order.is_digital]
    if not parts:
        return {}, False
    views = paying.views(db, parts, now=datetime.now(UTC), reader=paying.Reader.SHOP)
    return views, not buyer_payments.written(db, seller_id)


def seller_orders(
    db: Session,
    seller_id: uuid.UUID,
    language: str,
    *,
    status: str | None,
    before: uuid.UUID | None,
    limit: int,
    may_see_contact: bool,
) -> list[dict[str, Any]]:
    query = (
        select(SellerOrder, Order)
        .join(Order, Order.id == SellerOrder.order_id)
        .where(SellerOrder.seller_id == seller_id)
        .order_by(SellerOrder.id.desc())
        .limit(limit)
    )
    if status is not None:
        query = query.where(SellerOrder.status == status)
    if before is not None:
        query = query.where(SellerOrder.id < before)
    rows = db.execute(query).all()
    ids = [seller_order.id for seller_order, _ in rows]
    items, events = _items(db, ids), _events(db, ids)
    thumbs = _thumbs(db, items)
    shipments, intents = _shipments(db, ids), _intents(db, ids)
    tracking = _tracking(db, shipments)
    _name_the_riders(db, events, shipments)
    problems = _problems(db, ids, language, for_shop=True)
    reversed_fees = _reversed_fees(db, ids)
    free_now = founding.free_rule_at(db, seller_id, datetime.now(UTC))
    free_sales = _free_sales(db, ids)
    payments, missing = _digital_payments(db, seller_id, rows)
    asked, talks = _asked_and_said(db, [part for part, _ in rows])
    ends = last_days.last_days_of(db, [part for part, _ in rows])
    late = last_days.late_ones(db, [part for part, _ in rows], datetime.now(UTC))
    return [
        _seller_order_out(
            order, seller_order, items.get(seller_order.id, []), events.get(seller_order.id, []),
            shipments[seller_order.id], tracking.get(shipments[seller_order.id].id, []),
            intents[seller_order.id], language, may_see_contact=may_see_contact,
            problem=problems.get(seller_order.id), thumbs=thumbs,
            reversed_fee=seller_order.id in reversed_fees, free_now=free_now,
            free_sale_until=free_sales.get(seller_order.id),
            digital_payment=payments.get(seller_order.id), where_to_pay_missing=missing,
            asked=asked.get(seller_order.id), conversation=talks.get(seller_order.id),
            last_day=ends.get(seller_order.id), is_late=seller_order.id in late,
        )
        for seller_order, order in rows
    ]  # fmt: skip


def seller_order(
    db: Session,
    seller_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    language: str,
    *,
    may_see_contact: bool,
) -> dict[str, Any]:
    row = db.execute(
        select(SellerOrder, Order)
        .join(Order, Order.id == SellerOrder.order_id)
        .where(SellerOrder.id == seller_order_id, SellerOrder.seller_id == seller_id)
    ).first()
    if row is None:
        raise NotFound("order_not_found", "That order was not found.")
    found, order = row
    ids = [found.id]
    shipments, items, events = _shipments(db, ids), _items(db, ids), _events(db, ids)
    _name_the_riders(db, events, shipments)
    payments, missing = _digital_payments(db, seller_id, [(found, order)])
    asked, talks = _asked_and_said(db, [found])
    return _seller_order_out(
        order, found, items.get(found.id, []), events.get(found.id, []),
        shipments[found.id], _tracking(db, shipments).get(shipments[found.id].id, []),
        _intents(db, ids)[found.id], language, may_see_contact=may_see_contact,
        problem=_problems(db, ids, language, for_shop=True).get(found.id), thumbs=_thumbs(db, items),
        reversed_fee=found.id in _reversed_fees(db, ids),
        free_now=founding.free_rule_at(db, seller_id, datetime.now(UTC)),
        free_sale_until=_free_sales(db, ids).get(found.id),
        digital_payment=payments.get(found.id), where_to_pay_missing=missing,
        asked=asked.get(found.id), conversation=talks.get(found.id),
        last_day=last_days.last_days_of(db, [found]).get(found.id),
        is_late=bool(last_days.late_ones(db, [found], datetime.now(UTC))),
    )  # fmt: skip


# -- the seller's customers (blueprint S-11, D.4; D-106) -------------------------------------

# PROVISIONAL (P-106-4): how many of each customer's orders the list names.
CUSTOMER_RECENT_ORDERS = 5


def seller_customers(
    db: Session, seller_id: uuid.UUID, language: str, *, query: str | None, limit: int
) -> list[dict[str, Any]]:
    """The people this shop has served (S-11), built only from what its own
    order pages already show it: the seller orders whose buyer details are
    visible now (confirmed by the shop, and not ended without delivery, as
    `contact_visible` says), grouped by the phone number those pages show.
    A buyer's account is never named or linked; an order the shop cannot see
    the contact of, or one that ended undelivered, adds nothing. The route
    asks for the capability to see buyers' contacts (blueprint C.3).
    Newest customer first, by their latest order."""
    rows = db.execute(
        select(
            SellerOrder.id,
            SellerOrder.status,
            Shipment.mode,
            SellerOrder.confirmed_at,
            SellerOrder.created_at,
            SellerOrder.total_santim,
            Order.code,
            Order.address_snapshot,
        )
        .join(Order, Order.id == SellerOrder.order_id)
        .join(Shipment, Shipment.seller_order_id == SellerOrder.id)
        .where(SellerOrder.seller_id == seller_id, SellerOrder.confirmed_at.is_not(None))
        .order_by(SellerOrder.created_at.desc(), SellerOrder.id.desc())
    ).all()
    other = "en" if language == "am" else "am"
    found: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not contact_visible(row.status, row.confirmed_at is not None):
            continue
        address: dict[str, Any] = row.address_snapshot or {}
        phone = address.get("phone")
        if not isinstance(phone, str) or not phone:
            continue
        customer = found.get(phone)
        if customer is None:  # their latest order: its name and area are shown
            customer = found[phone] = {
                "phone": phone,
                "name": address.get("recipient_name") or "",
                "area_name": address.get(f"area_name_{language}")
                or address.get(f"area_name_{other}")
                or "",
                "orders": 0,
                "completed_orders": 0,
                "first_order_at": row.created_at,
                "last_order_at": row.created_at,
                "recent_orders": [],
            }
        customer["orders"] += 1
        if row.status == SellerOrderStatus.COMPLETED:
            customer["completed_orders"] += 1
        customer["first_order_at"] = row.created_at
        if len(customer["recent_orders"]) < CUSTOMER_RECENT_ORDERS:
            customer["recent_orders"].append({
                "seller_order_id": row.id, "order_code": row.code, "status": row.status,
                "delivery_method": row.mode, "placed_at": row.created_at,
                "total_santim": row.total_santim,
            })  # fmt: skip
    customers = list(found.values())
    wanted = (query or "").strip().casefold()
    if wanted:
        digits = "".join(ch for ch in wanted if ch.isdigit())
        customers = [
            c
            for c in customers
            if wanted in c["name"].casefold()
            or (len(digits) >= 3 and (digits in c["phone"] or _local(digits) in c["phone"]))
        ]
    return customers[:limit]


def _local(digits: str) -> str:
    """A number typed the local way, 09..., as the shown form has it: +2519..."""
    return "251" + digits[1:] if digits.startswith("0") else digits


# -- orders: staff ---------------------------------------------------------------------


# Of an order's address: what only somebody who follows the order up needs.
HOW_TO_REACH_THE_BUYER = frozenset(
    {"phone", "phone2", "landmark", "latitude", "longitude", "driver_notes", "gate_photo_id"}
)


def _staff_order_out(db: Session, order: Order | None, language: str) -> dict[str, Any]:
    if order is None:
        raise NotFound("order_not_found", "That order was not found.")
    out = _buyer_order_out(db, order, language, for_staff=True)
    out["tracking_path"] = None
    written = {
        one.seller_order_id: one
        for one in db.scalars(
            select(PhoneConfirmation).where(
                PhoneConfirmation.seller_order_id.in_([one["id"] for one in out["seller_orders"]])
            )
        )
    }
    for seller_order in out["seller_orders"]:
        seller_order["handover_code"] = None
        seller_order["can_report_problem"] = False
        said = written.get(seller_order["id"])
        seller_order["by_phone"] = {
            "possible": may_be_confirmed_by_phone(
                seller_order["status"],
                collected=seller_order["delivery_method"] == DeliveryMode.SHOP_COLLECTION,
            ),
            "reached": said.reached if said else None,
            "phone": said.phone if said else None,
            "confirmed_at": said.confirmed_at if said else None,
        }
    return out


# -- orders: the tracking page -------------------------------------------------------------

_TRACKING_ADDRESS_KEYS = (
    "zone_code", "zone_name_am", "zone_name_en", "area_name_am", "area_name_en", "city",
    "town_name_am", "town_name_en", "region_name_am", "region_name_en", "town_has_areas",
)  # fmt: skip


def tracking_view(db: Session, order: Order, language: str) -> dict[str, Any]:
    """The order as the secure link shows it (D.14): the timeline of every
    part, the expected time, the seller's and rider's contact once allowed,
    the items and totals. Not the recipient's name, phones or pin, and no
    action: those need the signed-in page.

    The handover code only on a guest's order (C-07, D-108; PROVISIONAL
    P-108-7, to be confirmed before going live): the link is a guest's only
    page, so it shows the code as the signed-in page does, from `ready`
    until the handover, or the guest could never receive the goods.
    A guest's link is handed to the browser that placed the order, and sent
    only where that browser asked for it (D-167: a Telegram, an address). A
    signed-in buyer's link never shows it (D-048).

    Nor does a signed-in buyer's link say why a part ended, why a delivery
    failed, or what the buyer wrote to the shop for an item (D-124): those are
    words of the buyer and the shop to each other, and the link may be with
    anybody. The status says what happened.

    Two actions, on a guest's order only: cancelling a shop's part before the
    shop answers, or once it is late (F-28, D-109, D-184;
    `service.cancel_by_guest` checks again), and
    reporting a problem and settling it (D-176). A signed-in buyer's link
    still offers none."""
    out = _buyer_order_out(db, order, language)
    guest = order.buyer_user_id is None
    out["tracking_path"] = None
    out["address"] = {key: out["address"].get(key) for key in _TRACKING_ADDRESS_KEYS}
    for seller_order in out["seller_orders"]:
        if not guest:
            # The buyer answers, and reads what staff ask, on their own page (D-134).
            seller_order["received"] = None
            seller_order["conversation"] = None
            seller_order["handover_code"] = None
            seller_order["pay_to"] = None
            seller_order["closed_reason"] = None
            seller_order["shipment"]["failure_reason"] = None
            for event in seller_order["events"]:
                event["reason"] = None
            for event in seller_order["shipment"]["events"]:
                event["note"] = None
            for item in seller_order["items"]:
                item["buyer_note"] = None
        seller_order["can_cancel"] = (
            guest
            and (seller_order["status"] in _GUEST_MAY_CANCEL or seller_order["is_late"])
            and seller_order["paid_at"] is None
        )
        seller_order["can_confirm_received"] = False
        if not guest:
            # A problem, and what was written about it, is for the signed-in page. A guest has none
            # but this one (D-176).
            seller_order["can_report_problem"] = False
            seller_order["problem"] = None
    return out


def staff_order(db: Session, code: str, language: str) -> dict[str, Any]:
    """The whole order by its code, for the orders desk (P11): every part,
    with the handover code left out. Staff never need it. Somebody on the phone often leaves out
    the two letters before it: then it is the order with today's ones, or else with the ones that
    were before (D-206). A whole code is looked for as it is, whatever its letters (D-196)."""
    signs = re.sub(r"[\s-]", "", code).upper()
    meant = [f"{signs[:2]}-{signs[2:]}", *order_codes_meant(code)]
    there = {o.code: o for o in db.scalars(select(Order).where(Order.code.in_(meant)))}
    return _staff_order_out(db, next((there[c] for c in meant if c in there), None), language)


def staff_order_by_id(db: Session, order_id: uuid.UUID, language: str) -> dict[str, Any]:
    return _staff_order_out(db, db.get(Order, order_id), language)


def staff_open_problems(
    db: Session, *, limit: int, between_them: bool = False
) -> list[dict[str, Any]]:
    """The cases waiting for a decision, the most urgent first (AD-09); or, `between_them`, those
    that shop and buyer are settling, of which staff have to do nothing (D-176). With
    them, the digital parts whose buyer paid and does not get the item (D-132):
    those wait for the shop, and staff follow them up."""
    rows = db.execute(
        select(DisputeCase, SellerOrder, Order, Store)
        .join(SellerOrder, SellerOrder.id == DisputeCase.seller_order_id)
        .join(Order, Order.id == SellerOrder.order_id)
        .join(Store, Store.seller_id == SellerOrder.seller_id)
        .where(
            DisputeCase.status != CaseStatus.RESOLVED,
            (DisputeCase.stage == CaseStage.STAFF) != between_them,
        )
        .order_by(DisputeCase.decision_due_at, DisputeCase.id)
        .limit(limit)
    ).all()
    found: list[dict[str, Any]] = [
        {
            "seller_order_id": seller_order.id,
            "order_code": order.code,
            "store_slug": store.slug,
            "problem_type": case.problem_type,
            "status": case.status,
            "opened_at": case.created_at,
            "decision_due_at": case.decision_due_at,
            "stage": case.stage,
            "staff_why": case.staff_why,
            "act_by": {CaseStage.SHOP: case.answer_due_at, CaseStage.DOING: case.do_by}.get(
                CaseStage(case.stage)
            ),
        }
        for case, seller_order, order, store in rows
    ]
    if between_them:
        return found
    decide = timedelta(hours=settings_store.get_int(db, "orders.problem_decision_hours"))
    unreleased = db.execute(
        select(
            DigitalPayment.seller_order_id,
            DigitalPayment.problem_reported_at,
            DigitalPayment.looked_at,
            Order,
            Store,
        )
        .join(SellerOrder, SellerOrder.id == DigitalPayment.seller_order_id)
        .join(Order, Order.id == SellerOrder.order_id)
        .join(Store, Store.seller_id == SellerOrder.seller_id)
        .where(paying.waiting_for_staff())
        .order_by(
            DigitalPayment.looked_at.asc().nulls_first(),
            DigitalPayment.problem_reported_at,
            DigitalPayment.seller_order_id,
        )
        .limit(limit)
    ).all()
    found += [
        {
            "seller_order_id": part_id,
            "order_code": order.code,
            "store_slug": store.slug,
            "problem_type": "paid_not_released",
            "status": CaseStatus.OPEN.value,
            "opened_at": reported_at,
            "decision_due_at": paying.due(reported_at, looked_at, decide),
            "looked_at": looked_at,
        }
        for part_id, reported_at, looked_at, order, store in unreleased
        if reported_at is not None
    ]
    # Orders whose buyer says they got them, and whose shop says they did not
    # (D-134).
    after_all = db.execute(
        select(ReceivedQuestion.seller_order_id, ReceivedQuestion.answered_at, Order, Store)
        .join(SellerOrder, SellerOrder.id == ReceivedQuestion.seller_order_id)
        .join(Order, Order.id == SellerOrder.order_id)
        .join(Store, Store.seller_id == SellerOrder.seller_id)
        .where(
            received.waiting_for_staff(),
            ReceivedQuestion.answer == ReceivedAnswer.YES,
            ReceivedQuestion.decision.is_(None),
        )
        .order_by(ReceivedQuestion.answered_at, ReceivedQuestion.seller_order_id)
        .limit(limit)
    ).all()
    found += [
        {
            "seller_order_id": part_id,
            "order_code": order.code,
            "store_slug": store.slug,
            "problem_type": "received_after_all",
            "status": CaseStatus.OPEN.value,
            "opened_at": answered_at,
            "decision_due_at": answered_at + decide,
        }
        for part_id, answered_at, order, store in after_all
        if answered_at is not None
    ]
    # `limit` of each: orders that wait for a shop never push a problem that
    # waits for a decision off the list.
    return sorted(found, key=lambda row: row["decision_due_at"])


def staff_problems_of_shop(
    db: Session, seller_id: uuid.UUID, *, limit: int
) -> list[dict[str, Any]]:
    """Every problem with an order of one shop, the newest first: also those that have ended, with
    how, and what was given back (D-189)."""
    rows = db.execute(
        select(DisputeCase, SellerOrder, Order.code, Store)
        .join(SellerOrder, SellerOrder.id == DisputeCase.seller_order_id)
        .join(Order, Order.id == SellerOrder.order_id)
        .join(Store, Store.seller_id == SellerOrder.seller_id)
        .where(SellerOrder.seller_id == seller_id)
        .order_by(DisputeCase.created_at.desc(), DisputeCase.id.desc())
        .limit(limit)
    ).all()
    return [
        {
            "seller_order_id": seller_order.id,
            "order_code": code,
            "store_slug": store.slug,
            "store_name": store.name,
            "problem_type": case.problem_type,
            "status": case.status,
            "opened_at": case.created_at,
            "decision_due_at": case.decision_due_at,
            "stage": case.stage,
            "staff_why": case.staff_why if case.stage == CaseStage.STAFF else None,
            "act_by": {CaseStage.SHOP: case.answer_due_at, CaseStage.DOING: case.do_by}.get(
                CaseStage(case.stage)
            ),
            "decision": case.decision,
            "ended_at": case.resolved_at,
            "given_back_santim": seller_order.given_back_santim,
        }
        for case, seller_order, code, store in rows
    ]


def shops_without_sale(db: Session, now: datetime) -> dict[str, Any]:
    """D-134: accepted orders that ended without a sale, for each shop and for
    all of them together, the shops with the most first."""
    shops, every = received.without_sale(db, now)
    names: dict[uuid.UUID, str] = dict(
        db.execute(select(Seller.id, Seller.trade_name).where(Seller.id.in_(list(shops)))).all()
    )

    def out(figures: received.WithoutSale) -> dict[str, Any]:
        return {**asdict(figures), "share": figures.share}

    return {
        "days": received.WITHOUT_SALE_DAYS,
        "all_shops": out(every),
        "shops": [
            {**out(figures), "seller_id": seller_id, "trade_name": names[seller_id]}
            for seller_id, figures in sorted(
                shops.items(),
                key=lambda item: (-item[1].without_sale, -item[1].accepted, str(item[0])),
            )
        ],
    }
