"""The goods came, and they are wrong (D-176): shop and buyer settle it, or staff decide.

A buyer, with an account or as a guest, reports a delivered part inside its problem window
(`report`), marks the goods that are wrong and says what they would like. The part is `disputed` from
then on and completes by no clock. Its case goes from stage to stage (`trust.models.CaseStage`):

* **shop** (`shop_answers`): another piece, a part of the money, all of it, or "I do not agree". It
  has `ANSWER_WITHIN`, and is reminded once.
* **buyer** (`buyer_answers`): yes or no to the offer whose number they have read. Until then the shop
  may change it.
* **doing** (`shop_says_done`): what was agreed must happen within `DO_WITHIN`.
* **check** (`buyer_says_whether`): the buyer says whether it is there. A buyer who says nothing is
  asked once more, and then it counts as done.
* **staff** (`decide`): the goods may be a fake or never came, or the two did not settle it. Staff can
  choose every way, also at any earlier stage, and say whether it has happened or is to be done.
* **done** (`_end`).

**What it costs.** All the money back: the part is refunded and pays no fee. A part of it: the part
completes, and MarkX's fee is on what the shop keeps of the price of the goods
(`service.charge_fee_for`). Another piece: it completes and pays the fee as every sale, once.

**Pieces.** Another piece is held from the moment it is offered, in a second reservation of the same
line, so that it is not sold meanwhile; it is not offered when none is left. It is free again when the
problem ends in another way, and leaves the shop's count otherwise. Goods that go back with the money
have left the count too, and are on sale again only when the shop says that they are good
(`goods_are_good`).

MarkX moves no money here and holds none: the shop pays the buyer directly (Release 1). Every act
holds the part's lock, which is what guards its case (D-050); then stock, as everywhere.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, exists, func, or_, select, text, update
from sqlalchemy.orm import Session, aliased

from markx.audit import service as audit
from markx.audit.service import Actor
from markx.catalog import choices
from markx.catalog.models import Product, ProductVariant
from markx.core import settings_store
from markx.core.errors import Conflict, NotFound, ValidationFailed
from markx.core.security import decrypt_text, encrypt_text
from markx.delivery.models import Shipment
from markx.offers import digital as digital_items
from markx.offers import family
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
from markx.orders import service
from markx.orders.models import ActorType, Order, OrderItem, SellerOrder, SellerOrderStatus
from markx.payments.models import IntentStatus, PaymentIntent
from markx.sellers.models import Seller, SellerMember
from markx.trust.models import (
    WISHES,
    CaseDecision,
    CaseStage,
    CaseStatus,
    DisputeCase,
    DisputeItem,
    DisputeReplacedItem,
    ProblemType,
    StaffWhy,
    Way,
)

logger = logging.getLogger(__name__)

# PROVISIONAL (P-176-1), named by the founder: the shop's time to answer, by the clock, and when it is
# reminded.
ANSWER_WITHIN = timedelta(hours=48)
REMINDED_BEFORE = timedelta(hours=24)
# PROVISIONAL (P-176-2): a buyer who says nothing is asked once more after two days. After three it
# counts as done (named by the founder); an offer that nobody answers goes to staff then.
ASKED_AGAIN_AFTER = timedelta(days=2)
SILENT_AFTER = timedelta(days=3)
# PROVISIONAL (P-176-3), named by the founder: the shop's time to do what was agreed.
DO_WITHIN = timedelta(days=5)
# Goods that go to another town, or come back from it, travel for days: so many as were promised for
# the first way are added to what the shop must do, and to how long a buyer waits for another piece
# before MarkX asks (D-180, PROVISIONAL P-180-5).
REASON_MAX_CHARS = 500
# PROVISIONAL (P-176-8): each answer of the shop is a message to the buyer.
ANSWERS_MAX = 10
BATCH = 200

# These always go to staff, as before (the founder's request, part 2, point 4).
STAFF_DECIDE = frozenset({ProblemType.SUSPECTED_FAKE, ProblemType.NOT_RECEIVED})
_OF_A_DIGITAL_ITEM = frozenset({ProblemType.FILE_DOES_NOT_OPEN, ProblemType.KEY_DOES_NOT_WORK})
_OF_GOODS = frozenset({ProblemType.DOES_NOT_FIT})
DECISION_OF = {
    Way.ALL_BACK: CaseDecision.SELLER_REFUNDED,
    Way.PART_BACK: CaseDecision.PART_BACK,
    Way.ANOTHER_PIECE: CaseDecision.ANOTHER_PIECE,
}
_WAY_OF = {decision: way for way, decision in DECISION_OF.items()}
AGREED = "The shop and the buyer agreed."


def _case(db: Session, part: SellerOrder) -> DisputeCase:
    case = db.scalar(
        select(DisputeCase)
        .where(DisputeCase.seller_order_id == part.id)
        .execution_options(populate_existing=True)
    )
    if case is None:
        raise NotFound("problem_not_found", "No problem was reported on this order.")
    if case.stage != CaseStage.DONE and not _wrong(db, case):
        # Written by the program as it was before D-176, while the new one took its place.
        _mark(db, case, {item.id: item.quantity for item in _items(db, part)})
    if case.stage == CaseStage.SHOP and case.problem_type in STAFF_DECIDE:
        # So too; the scheduled job brings it to staff if nobody comes by.
        _to_staff(db, part, case, StaffWhy.KIND, service._now())
    return case


def _mark(db: Session, case: DisputeCase, wrong: Mapping[uuid.UUID, int]) -> None:
    db.add_all(
        DisputeItem(case_id=case.id, order_item_id=item_id, quantity=many)
        for item_id, many in wrong.items()
    )
    db.flush()


def _refuse_if_over(case: DisputeCase) -> None:
    if case.stage == CaseStage.DONE:
        raise Conflict("problem_already_resolved", "This problem has already ended.")


def _items(db: Session, part: SellerOrder) -> list[OrderItem]:
    return list(
        db.scalars(
            select(OrderItem).where(OrderItem.seller_order_id == part.id).order_by(OrderItem.id)
        )
    )


def _wrong(db: Session, case: DisputeCase) -> dict[uuid.UUID, DisputeItem]:
    """The lines that are wrong."""
    return {
        one.order_item_id: one
        for one in db.scalars(select(DisputeItem).where(DisputeItem.case_id == case.id))
    }


# -- another size in its place (D-209) --------------------------------------------------------------


def sizes_of(db: Session, offer_ids: Sequence[uuid.UUID], language: str) -> dict[uuid.UUID, list[dict[str, Any]]]:  # fmt: skip
    """For each of these offers the sizes and colours in which its product is sold now, and how many
    are free of each; none for a product that has one version."""
    its = aliased(ProductVariant)
    products: dict[uuid.UUID, Product] = {}
    for offer_id, product in db.execute(
        select(Offer.id, Product)
        .join(its, its.id == Offer.variant_id)
        .join(Product, Product.id == its.product_id)
        .where(Offer.id.in_(offer_ids), Product.choices.is_not(None))
    ):
        products[offer_id] = product
    several = family.of_products(db, products.values())
    return {
        offer_id: [
            {
                "offer_id": one.offer.id,
                "label": choices.label(product.choices, one.variant.choice or [], language),
                "available": one.available,
            }
            for one in several.get(product.id, [])
        ]
        for offer_id, product in products.items()
    }


def _in_its_place(bought: uuid.UUID, other: uuid.UUID | None) -> uuid.UUID | None:
    """The same size again is the same goods, and no other one."""
    return None if other == bought else other


def _say_which(
    db: Session, part: SellerOrder, case: DisputeCase, others: Mapping[uuid.UUID, uuid.UUID] | None
) -> bool:
    """Which size takes the place of which line: a size of the same product. None: as it was said
    before. Whether that is another one than before."""
    if others is None:
        return False
    wrong = _wrong(db, case)
    bought = {item.id: item.offer_id for item in _items(db, part)}
    sold = sizes_of(db, list(bought.values()), "en")
    for item_id, offer_id in others.items():
        there = {one["offer_id"] for one in sold.get(bought.get(item_id, item_id), [])}
        if item_id not in wrong or offer_id not in there:
            raise ValidationFailed(
                "problem_size", "Choose a size or colour in which this product is sold."
            )
    changed = False
    words = family.choices_of(db, others.values())
    for item_id, one in wrong.items():
        other = _in_its_place(bought[item_id], others.get(item_id))
        changed = changed or one.other_offer_id != other
        if one.other_offer_id != other:
            # What it is called stays with the problem, whatever the shop calls its goods later.
            one.other_choice = words[other] if other else None
        one.other_offer_id = other
    db.flush()
    return changed


# -- the report ------------------------------------------------------------------------------------


def report(
    db: Session,
    order: Order,
    part: SellerOrder,
    *,
    user_id: uuid.UUID | None,
    problem_type: str,
    description: str,
    wish: str = "unknown",
    wrong: Mapping[uuid.UUID, int] | None = None,
    sizes: Mapping[uuid.UUID, uuid.UUID] | None = None,
    now: datetime | None = None,
) -> SellerOrder:
    """The buyer reports a problem (`delivered -> disputed`, C-16), only on a delivered part and only
    inside its problem window; a guest by the order's own link, in the same time and words. `wrong`:
    the lines that are wrong, and how many of each; none named: all of them. `sizes`: the size that
    would fit, for lines of a product in several (D-209). The caller holds the part."""
    now = now or service._now()
    if part.status != SellerOrderStatus.DELIVERED:
        raise Conflict(
            "order_not_delivered", "A problem can be reported only on a delivered order."
        )
    window_end = part.problem_window_ends_at
    if window_end is None or now >= window_end:
        raise Conflict("problem_window_closed", "The time to report a problem has passed.")
    if problem_type in (_OF_GOODS if order.is_digital else _OF_A_DIGITAL_ITEM):
        raise ValidationFailed(
            "problem_type_unfit", "Choose what is wrong with what you bought: another word fits."
        )
    if wish not in WISHES:
        raise ValidationFailed("problem_wish", "Choose what you would like.")
    bought = {item.id: item.quantity for item in _items(db, part)}
    marked = dict(wrong or bought)
    if any(not 0 < many <= bought.get(item_id, 0) for item_id, many in marked.items()):
        raise ValidationFailed(
            "problem_items", "Mark goods of this order, and not more of them than you bought."
        )
    service._move(
        db, part, SellerOrderStatus.DISPUTED, actor_type=ActorType.BUYER, actor_user_id=user_id,
        reason=problem_type, now=now,
    )  # fmt: skip
    due = now + ANSWER_WITHIN
    case = DisputeCase(
        seller_order_id=part.id, opened_by_user_id=user_id, problem_type=problem_type,
        description=description, wish=wish, stage=CaseStage.SHOP.value, answer_due_at=due,
        decision_due_at=due + _to_decide(db),
    )  # fmt: skip
    db.add(case)
    db.flush()
    _mark(db, case, marked)
    _say_which(db, part, case, sizes)
    service._notify_buyer(db, part, order, "order.problem_reported")
    service._notify_seller(db, part, order, "order.problem_reported_for_seller")
    if problem_type in STAFF_DECIDE:
        case.answer_due_at = None
        _to_staff(db, part, case, StaffWhy.KIND, now)
    return part


def _to_decide(db: Session) -> timedelta:
    return timedelta(hours=settings_store.get_int(db, "orders.problem_decision_hours"))


def _to_staff(
    db: Session, part: SellerOrder, case: DisputeCase, why: StaffWhy, now: datetime
) -> None:
    """From now on staff decide, and hear of it."""
    case.stage = CaseStage.STAFF.value
    case.staff_why = why.value
    case.staff_since = now
    case.decision_due_at = now + _to_decide(db)
    db.flush()
    staff_events.note(
        db, StaffEventKind.PROBLEM_REPORTED, seller_id=part.seller_id, seller_order_id=part.id
    )


# -- the shop's answer -----------------------------------------------------------------------------


def _amount(part: SellerOrder, amount_santim: int | None) -> int:
    if amount_santim is None or not 0 < amount_santim < part.items_total_santim:
        raise ValidationFailed(
            "problem_amount",
            "A part of the money is more than nothing and less than the price of the goods.",
            details={"below_santim": part.items_total_santim},
        )
    return amount_santim


def _words(reason: str | None) -> str | None:
    cleaned = (reason or "").strip() or None
    if cleaned is not None and len(cleaned) > REASON_MAX_CHARS:
        raise ValidationFailed(
            "problem_reason", f"At most {REASON_MAX_CHARS} characters are kept here."
        )
    return cleaned


def shop_answers(
    db: Session,
    seller: Seller,
    member: SellerMember,
    seller_order_id: uuid.UUID,
    *,
    way: Way,
    amount_santim: int | None = None,
    goods_back: bool = False,
    reason: str | None = None,
    sizes: Mapping[uuid.UUID, uuid.UUID] | None = None,
    now: datetime | None = None,
) -> SellerOrder:
    """What the shop offers, or that it does not agree. The same answer again changes nothing: its
    answer was lost on the way. `sizes`: with another piece, the size that takes the place of a line
    (D-209); none named: the one that the buyer wished for, or the same goods."""
    part = service._own_seller_order(db, seller, member, seller_order_id)
    now = now or service._now()
    case = _case(db, part)
    order = service._parent(db, part)
    amount = _amount(part, amount_santim) if way == Way.PART_BACK else None
    goods_back = goods_back and way == Way.ALL_BACK and not order.is_digital
    reason = _words(reason)
    if way == Way.NONE and (reason is None or len(reason) < 3):
        raise ValidationFailed("problem_reason", "Write why you do not agree: the buyer reads it.")
    same = (case.way, case.amount_santim, case.goods_back, case.way_reason) == (
        way.value, amount, goods_back, reason,
    )  # fmt: skip
    another_size = way == Way.ANOTHER_PIECE and _another_size(db, case, sizes)
    if (
        same
        and not another_size
        and (
            case.stage == CaseStage.BUYER
            or (case.stage == CaseStage.STAFF and case.staff_why == StaffWhy.DISAGREES)
        )
    ):
        return part
    _refuse_if_over(case)
    if case.stage not in (CaseStage.SHOP, CaseStage.BUYER):
        raise Conflict(
            "problem_answer_over",
            "This problem does not wait for your answer any more. The page shows how it stands.",
        )
    if case.offer_number >= ANSWERS_MAX and way != Way.NONE:
        raise Conflict(
            "problem_answers_used",
            "You have changed your answer often enough. The buyer answers the one that stands.",
        )
    _hold_counts(db, part, sizes)
    if way != Way.ANOTHER_PIECE:
        _free_replacement(db, part, member.user_id, now)
    elif _say_which(db, part, case, sizes) or case.way != Way.ANOTHER_PIECE:
        _free_replacement(db, part, member.user_id, now)
        if not _hold_replacement(db, case, member.user_id, now):
            raise Conflict(
                "no_piece_left",
                "No other piece is left. Correct your stock first, or offer the money.",
            )
    case.way, case.amount_santim, case.goods_back = way.value, amount, goods_back
    case.way_reason = reason
    case.offer_number += 1
    case.offered_at = now
    case.asked_again_at = None
    case.status = CaseStatus.SELLER_RESPONDED.value
    db.flush()
    if way == Way.NONE:
        _to_staff(db, part, case, StaffWhy.DISAGREES, now)
        service._notify_buyer(db, part, order, "order.problem_not_agreed")
    else:
        case.stage = CaseStage.BUYER.value
        db.flush()
        service._notify_buyer(db, part, order, "order.problem_offer")
    return part


# -- the buyer's yes or no --------------------------------------------------------------------------


def buyer_answers(
    db: Session,
    order: Order,
    part: SellerOrder,
    *,
    user_id: uuid.UUID | None,
    yes: bool,
    offer_number: int,
    words: str | None = None,
    now: datetime | None = None,
) -> None:
    """Yes: they have agreed, and the shop does it. No: staff decide. The caller holds the part."""
    now = now or service._now()
    case = _case(db, part)
    if offer_number == case.offer_number and (
        (yes and case.settled_by == "both")
        or (not yes and case.stage == CaseStage.STAFF and case.staff_why == StaffWhy.BUYER_NO)
    ):
        return  # the same press again
    _refuse_if_over(case)
    if case.stage != CaseStage.BUYER or offer_number != case.offer_number:
        raise Conflict(
            "problem_offer_changed",
            "The shop's offer is not what it was. Read how it stands now, and answer then.",
        )
    if yes:
        _settle(db, part, case, "both", now)
        db.flush()
        service._notify_seller(db, part, order, "order.problem_agreed_for_seller")
        return
    if words is not None and words.strip():
        service._add_dispute_message(
            db, part, author_type=ActorType.BUYER, user_id=user_id, body=words.strip(),
            idempotency_key=None,
        )  # fmt: skip
    _to_staff(db, part, case, StaffWhy.BUYER_NO, now)
    service._notify_seller(db, part, order, "order.problem_with_staff_for_seller")


def _days_of_the_way(db: Session, part: SellerOrder) -> timedelta:
    """How long goods travel between the shop and this buyer; nothing within one town."""
    hours = db.scalar(
        select(Shipment.promised_hours).where(
            Shipment.seller_order_id == part.id, Shipment.to_other_town
        )
    )
    return timedelta(hours=hours or 0)


def _settle(db: Session, part: SellerOrder, case: DisputeCase, by: str, now: datetime) -> None:
    case.settled_by, case.settled_at = by, now
    case.do_by = now + DO_WITHIN + _days_of_the_way(db, part)
    case.stage = CaseStage.DOING.value
    case.asked_again_at = None
    case.staff_why = None


# -- it must also happen ---------------------------------------------------------------------------


def shop_says_done(
    db: Session,
    seller: Seller,
    member: SellerMember,
    seller_order_id: uuid.UUID,
    *,
    keys: Mapping[uuid.UUID, str] | None = None,
    now: datetime | None = None,
) -> SellerOrder:
    """ "I have paid it back", or "the other piece is there"; also late, as long as nobody has
    decided. Of a digital item another one takes the place of the first at this moment: the key that
    the shop types, or the file or link that the listing has now."""
    part = service._own_seller_order(db, seller, member, seller_order_id)
    now = now or service._now()
    case = _case(db, part)
    if case.stage == CaseStage.CHECK:
        return part
    _refuse_if_over(case)
    late = case.stage == CaseStage.STAFF and case.staff_why == StaffWhy.NOT_DONE
    if case.stage != CaseStage.DOING and not late:
        raise Conflict("problem_nothing_to_do", "Nothing was agreed that you could have done yet.")
    order = service._parent(db, part)
    if order.is_digital and case.way == Way.ANOTHER_PIECE:
        _another_digital_item(db, part, case, keys or {})
    case.stage = CaseStage.CHECK.value
    case.said_done_at = now
    case.asked_again_at = None
    case.staff_why = None
    db.flush()
    service._notify_buyer(db, part, order, "order.problem_is_it_there")
    return part


def _another_digital_item(
    db: Session, part: SellerOrder, case: DisputeCase, keys: Mapping[uuid.UUID, str]
) -> None:
    wrong = _wrong(db, case)
    for item in _items(db, part):
        one = wrong.get(item.id)
        if one is None:
            continue
        old = DisputeReplacedItem(case_id=case.id, order_item_id=item.id)
        if item.digital_delivery == DigitalDelivery.KEY:
            key = service.checked_key(item.id, keys.get(item.id))
            if item.digital_key_encrypted and decrypt_text(item.digital_key_encrypted) == key:
                raise Conflict(
                    "digital_key_same", "The buyer has this key already. Write the new one."
                )
            old.key_encrypted = item.digital_key_encrypted
            item.digital_key_encrypted = encrypt_text(key)
        else:
            asset = digital_items.current_asset(db, item.offer_id)
            if asset is None or asset.id == item.digital_asset_id:
                raise Conflict(
                    "digital_file_same",
                    "Put the new file or link into your listing first. The buyer has this one.",
                )
            old.asset_id = item.digital_asset_id
            item.digital_asset_id = asset.id
        db.add(old)
    db.flush()


def buyer_says_whether(
    db: Session,
    order: Order,
    part: SellerOrder,
    *,
    user_id: uuid.UUID | None,
    yes: bool,
    now: datetime | None = None,
) -> None:
    """The money, or the other piece, is there: the problem ends. "Not yet": staff look. A yes counts
    at any time after it was settled, also when the shop has not said so. The caller holds the
    part."""
    now = now or service._now()
    case = _case(db, part)
    if yes and case.stage == CaseStage.DONE and case.settled_by is not None:
        return
    _refuse_if_over(case)
    if yes and case.settled_by is not None:
        _end(db, part, case, done_by="buyer", actor_type=ActorType.BUYER, user_id=user_id, now=now)
        return
    if case.stage == CaseStage.STAFF and case.staff_why == StaffWhy.BUYER_SAYS_NOT:
        return
    if case.stage != CaseStage.CHECK:
        raise Conflict("problem_nothing_to_confirm", "The shop has not said that it is done.")
    _to_staff(db, part, case, StaffWhy.BUYER_SAYS_NOT, now)
    service._notify_seller(db, part, order, "order.problem_not_there_for_seller")


# -- the end ---------------------------------------------------------------------------------------


def _end(
    db: Session,
    part: SellerOrder,
    case: DisputeCase,
    *,
    done_by: str,
    actor_type: ActorType,
    user_id: uuid.UUID | None,
    now: datetime,
    news: bool = True,
) -> None:
    """What was settled has happened: the part ends as it was settled, and so does the case."""
    way = Way(case.way or Way.NONE)
    decision = DECISION_OF[way]
    _hold_counts(db, part)
    if way == Way.ALL_BACK:
        _refund(db, part, actor_type=actor_type, user_id=user_id, now=now)
    else:
        service.complete_seller_order(
            db, part, actor_type=actor_type, actor_user_id=user_id, now=now, quiet=True,
            given_back_santim=case.amount_santim or 0,
        )  # fmt: skip
        staff_events.note_order(db, StaffEventKind.ORDER_DONE, part)  # if it is paid
    case.stage = CaseStage.DONE.value
    case.status = CaseStatus.RESOLVED.value
    case.decision = decision.value
    case.decision_reason = case.way_reason or AGREED
    case.done_by = done_by
    case.resolved_at = now
    db.flush()
    if news:
        order = service._parent(db, part)
        service._notify_buyer(db, part, order, "order.problem_settled")
        service._notify_seller(db, part, order, "order.problem_settled_for_seller")


def _refund(
    db: Session,
    part: SellerOrder,
    *,
    actor_type: ActorType,
    user_id: uuid.UUID | None,
    now: datetime,
) -> None:
    """`disputed -> refunded`. MarkX holds no money, so this records that the shop gave the buyer's
    money back directly (G.6), with what the delivery cost. No fee is charged: it is charged only at
    completion, which a refunded part never reaches (D-050). The goods have left the shop's count;
    that they came back, and are good, only the shop can say (`goods_are_good`)."""
    _free_replacement(db, part, user_id, now)
    service._move(
        db, part, SellerOrderStatus.REFUNDED, actor_type=actor_type, actor_user_id=user_id,
        reason=CaseDecision.SELLER_REFUNDED.value, now=now,
    )  # fmt: skip
    part.given_back_santim = part.total_santim
    service._commit_held_stock(db, part, actor_user_id=user_id, now=now)
    # Nothing is owed any more on a part the buyer never paid for.
    db.execute(
        update(PaymentIntent)
        .where(
            PaymentIntent.seller_order_id == part.id, PaymentIntent.status == IntentStatus.PENDING
        )
        .values(status=IntentStatus.CANCELLED.value)
    )
    db.flush()


# -- the pieces ------------------------------------------------------------------------------------


def _another_size(
    db: Session, case: DisputeCase, sizes: Mapping[uuid.UUID, uuid.UUID] | None
) -> bool:
    """Whether these are other sizes than those that were said before."""
    if sizes is None:
        return False
    wrong = _wrong(db, case)
    bought = dict(
        db.execute(select(OrderItem.id, OrderItem.offer_id).where(OrderItem.id.in_(wrong))).all()
    )
    return any(
        one.other_offer_id != _in_its_place(bought[item_id], sizes.get(item_id))
        for item_id, one in wrong.items()
    )


def _hold_counts(
    db: Session, part: SellerOrder, sizes: Mapping[uuid.UUID, uuid.UUID] | None = None
) -> None:
    """Every count that settling this order can touch, before the first of them changes and in the
    order in which everybody locks them: of what was bought, of what is held in its place, and of what
    takes its place now. One size may be given back after another one was held (D-209)."""
    touched = {
        *db.scalars(select(OrderItem.offer_id).where(OrderItem.seller_order_id == part.id)),
        *db.scalars(
            select(InventoryReservation.offer_id)
            .join(OrderItem, OrderItem.id == InventoryReservation.order_item_id)
            .where(
                OrderItem.seller_order_id == part.id,
                InventoryReservation.status == ReservationStatus.HELD,
            )
        ),
        *db.scalars(
            select(DisputeItem.other_offer_id)
            .join(OrderItem, OrderItem.id == DisputeItem.order_item_id)
            .where(OrderItem.seller_order_id == part.id, DisputeItem.other_offer_id.is_not(None))
        ),
        *(sizes or {}).values(),
    }
    db.scalars(
        select(Inventory)
        .join(Offer, Offer.id == Inventory.offer_id)
        .where(Inventory.offer_id.in_(touched), Offer.seller_id == part.seller_id)
        .order_by(Inventory.offer_id)
        .with_for_update(of=Inventory)
        .execution_options(populate_existing=True)
    ).all()


def _hold_replacement(
    db: Session, case: DisputeCase, user_id: uuid.UUID | None, now: datetime, *,
    left_the_shop: bool = False,
) -> bool:  # fmt: skip
    """Another piece of each line that is wrong, held as the first one was, or the other size in its
    place (D-209). Nothing is held for goods
    without a count: made to order, or digital. False: one of them has none left, and nothing is
    held; unless they have `left_the_shop` already: then the others are held all the same, and the
    count of that one may say so too."""
    ordered = db.execute(
        select(
            InventoryReservation.order_item_id,
            func.coalesce(DisputeItem.other_offer_id, InventoryReservation.offer_id),
            DisputeItem.quantity,
        )
        .join(DisputeItem, DisputeItem.order_item_id == InventoryReservation.order_item_id)
        .where(DisputeItem.case_id == case.id, ~InventoryReservation.replacement)
        .order_by(InventoryReservation.offer_id, InventoryReservation.id)
    ).all()
    with db.begin_nested() as all_or_none:
        # In the order in which everybody locks the counts.
        for item_id, offer_id, many in sorted(ordered, key=lambda one: (one[1], one[0])):
            if not offers.hold_stock(
                db, offer_id, many, reference_type="order_item",
                reference_id=item_id, actor_user_id=user_id,
            ):  # fmt: skip
                if left_the_shop:
                    continue
                all_or_none.rollback()
                return False
            db.add(
                InventoryReservation(
                    offer_id=offer_id, order_item_id=item_id, quantity=many,
                    replacement=True, expires_at=now + timedelta(days=30),
                )
            )  # fmt: skip
            db.flush()
    return True


def _free_replacement(
    db: Session, part: SellerOrder, user_id: uuid.UUID | None, now: datetime
) -> None:
    held = db.scalars(
        select(InventoryReservation)
        .join(OrderItem, OrderItem.id == InventoryReservation.order_item_id)
        .where(
            OrderItem.seller_order_id == part.id,
            InventoryReservation.replacement,
            InventoryReservation.status == ReservationStatus.HELD,
        )
        .order_by(InventoryReservation.offer_id, InventoryReservation.id)
        .with_for_update(of=InventoryReservation)
    ).all()
    for one in held:
        offers.release_stock(
            db, one.offer_id, one.quantity, reference_type="order_item",
            reference_id=one.order_item_id, actor_user_id=user_id,
        )  # fmt: skip
        one.status = ReservationStatus.RELEASED.value
        one.closed_at = now
    db.flush()


def another_piece_is_there(db: Session, case: DisputeCase) -> bool:
    """Whether the shop can offer another piece of everything that is wrong: for its page. Of a
    product in several sizes any of them may do (D-209)."""
    if case.way == Way.ANOTHER_PIECE:
        return True
    of_it, its, left = aliased(ProductVariant), aliased(ProductVariant), aliased(Inventory)
    other = aliased(Offer)
    another_size = (
        exists()
        .where(
            of_it.id == OrderItem.variant_id,
            its.product_id == of_it.product_id,
            its.choice.is_not(None),
            other.variant_id == its.id,
            other.status != OfferStatus.REMOVED,
            left.offer_id == other.id,
            left.on_hand - left.reserved >= DisputeItem.quantity,
        )
        .correlate(OrderItem, DisputeItem)
    )
    short = db.scalar(
        select(DisputeItem.order_item_id)
        .join(OrderItem, OrderItem.id == DisputeItem.order_item_id)
        .join(InventoryReservation, InventoryReservation.order_item_id == OrderItem.id)
        .join(Inventory, Inventory.offer_id == OrderItem.offer_id)
        .where(
            DisputeItem.case_id == case.id,
            Inventory.on_hand - Inventory.reserved < DisputeItem.quantity,
            ~another_size,
        )
        .limit(1)
    )
    return short is None


def goods_may_be_back(db: Session, part: SellerOrder, case: DisputeCase) -> bool:
    """Whether the shop is still to say what of the goods is good to sell again: the money went back
    and the goods with it; or another piece was sent for one that was wrong, whose first one the
    shop may have by now (D-185). Only pieces that are counted."""
    if case.stage != CaseStage.DONE or case.goods_good_at is not None:
        return False
    if case.goods_back:
        return True
    if case.way != Way.ANOTHER_PIECE or case.decision != CaseDecision.ANOTHER_PIECE:
        return False
    return bool(
        db.scalar(
            select(
                exists().where(
                    InventoryReservation.order_item_id == DisputeItem.order_item_id,
                    DisputeItem.case_id == case.id,
                    InventoryReservation.status == ReservationStatus.COMMITTED,
                    ~InventoryReservation.replacement,
                )
            )
        )
    )


def goods_are_good(
    db: Session,
    actor: Actor,
    seller: Seller,
    member: SellerMember,
    seller_order_id: uuid.UUID,
    *,
    good: Sequence[uuid.UUID],
    now: datetime | None = None,
) -> SellerOrder:
    """The goods are back and the shop has looked at them: those that are good are on sale again, once.
    None of them is an answer too."""
    part = service._own_seller_order(db, seller, member, seller_order_id)
    now = now or service._now()
    case = _case(db, part)
    if case.goods_good_at is not None:
        return part
    if not goods_may_be_back(db, part, case):
        raise Conflict("goods_not_back", "No goods of this order go back to you.")
    left = {
        one.order_item_id: one
        for one in db.scalars(
            select(InventoryReservation)
            .join(OrderItem, OrderItem.id == InventoryReservation.order_item_id)
            .where(
                OrderItem.seller_order_id == part.id,
                InventoryReservation.status == ReservationStatus.COMMITTED,
                ~InventoryReservation.replacement,
            )
        )
    }
    if set(good) - {item.id for item in _items(db, part)}:
        raise ValidationFailed("problem_items", "Mark goods of this order.")
    # Another piece was sent in the place of one: the first one comes back, and of a line of three only
    # as many as were wrong (D-185).
    wrong = _wrong(db, case) if case.way == Way.ANOTHER_PIECE else None
    if wrong is not None and set(good) - wrong.keys():
        raise ValidationFailed("problem_items", "Mark goods that another piece was sent for.")
    for one in sorted((left[i] for i in set(good) if i in left), key=lambda r: (r.offer_id, r.id)):
        pieces = one.quantity if wrong is None else wrong[one.order_item_id].quantity
        offers.take_back(
            db, one.offer_id, pieces, reference_type="order_item",
            reference_id=one.order_item_id, actor_user_id=member.user_id,
        )  # fmt: skip
    case.goods_good_at = now
    db.flush()
    audit.record_by(
        db, actor, "dispute.goods_good", "dispute_case", case.id,
        after={"seller_order_id": str(part.id), "good": sorted(str(one) for one in set(good))},
    )  # fmt: skip
    return part


# -- staff -----------------------------------------------------------------------------------------


def decide(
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
    """Staff decide a reported problem (G.7, AD-09), with a written reason, whatever its stage.

    `no_action`: the part completes as any other. Any other way has `happened`, and the part ends
    with it; or it has not, and the shop does it now as if both had agreed."""
    assert actor.user_id is not None, "a dispute is decided by a signed-in member of staff"
    part = service._lock_seller_order(db, seller_order_id)
    service._refuse_staff_conflict(db, actor, part, "dispute.resolve")
    # The clock is read once this decision holds the order, so `resolved_at`
    # is the moment it took effect: a reply that got the lock first is always
    # stamped before it, never after.
    now = now or service._now()
    if part.status != SellerOrderStatus.DISPUTED:
        raise Conflict("order_not_disputed", "No problem is waiting for a decision on this order.")
    case = _case(db, part)
    order = service._parent(db, part)
    goods_returned = goods_returned and not order.is_digital  # as in the shop's own answer
    if goods_returned and decision != CaseDecision.SELLER_REFUNDED:
        raise ValidationFailed(
            "goods_returned_without_refund",
            "Goods that went back to the shop mean a refund, not a completed order.",
        )
    before = {
        "status": SellerOrderStatus.DISPUTED.value, "stage": case.stage, "way": case.way,
        "amount_santim": case.amount_santim, "way_reason": case.way_reason,
        "goods_back": case.goods_back, "settled_by": case.settled_by,
    }  # fmt: skip
    if case.way is not None and case.settled_by != "staff":
        # What the shop had answered stays there to read.
        case.shop_way, case.shop_amount_santim = case.way, case.amount_santim
        case.shop_goods_back, case.shop_reason = case.goods_back, case.way_reason
    _hold_counts(db, part, sizes)
    if decision == CaseDecision.NO_ACTION:
        _free_replacement(db, part, actor.user_id, now)
        service.complete_seller_order(
            db, part, actor_type=ActorType.STAFF, actor_user_id=actor.user_id, now=now
        )
        staff_events.note_order(db, StaffEventKind.ORDER_DONE, part)  # if it is paid
        case.stage = CaseStage.DONE.value
        case.status = CaseStatus.RESOLVED.value
        case.decision, case.decision_reason = decision.value, reason
        # What had been agreed before does not hold: this is the end that staff decided.
        case.settled_by = case.settled_at = case.do_by = None
        case.resolved_at = now
        # The decision itself, to both sides (D-092): completion alone does
        # not say that staff looked at the problem and decided.
        told = ("dispute.decided", "dispute.decided_for_seller")
    else:
        way = _WAY_OF[decision]
        amount = _amount(part, amount_santim) if way == Way.PART_BACK else None
        if way != Way.ANOTHER_PIECE:
            _free_replacement(db, part, actor.user_id, now)
        elif _say_which(db, part, case, sizes) or case.way != Way.ANOTHER_PIECE:
            _free_replacement(db, part, actor.user_id, now)
            if not _hold_replacement(db, case, actor.user_id, now, left_the_shop=happened):
                raise Conflict("no_piece_left", "The shop has no other piece left.")
        case.way, case.amount_santim = way.value, amount
        case.goods_back = goods_returned
        case.way_reason = reason
        _settle(db, part, case, "staff", now)
        db.flush()
        if happened:
            _end(
                db, part, case, done_by="staff", actor_type=ActorType.STAFF, user_id=actor.user_id,
                now=now, news=False,
            )  # fmt: skip
            told = (
                ("order.refunded", "order.refunded_for_seller")
                if way == Way.ALL_BACK
                else ("dispute.decided", "dispute.decided_for_seller")
            )
        else:
            told = ("order.problem_decided", "order.problem_decided_for_seller")
    case.resolved_by_user_id = actor.user_id
    db.flush()
    service._notify_buyer(db, part, order, told[0])
    service._notify_seller(db, part, order, told[1])
    audit.record_by(
        db, actor, "dispute.resolve", "dispute_case", case.id,
        before=before,
        after={
            "seller_order_id": str(part.id), "decision": decision.value,
            "goods_returned": goods_returned, "amount_santim": case.amount_santim,
            "happened": happened, "reason": reason,
        },
    )  # fmt: skip
    return part


# -- the clock -------------------------------------------------------------------------------------


def silent_at(case: DisputeCase, shipment: Shipment | None) -> datetime | None:
    """When this problem goes on without a word of the buyer's, as `_due` works it out: the pages say
    this day and none of their own."""
    if case.asked_again_at is not None:
        return case.asked_again_at + (SILENT_AFTER - ASKED_AGAIN_AFTER)
    if case.stage == CaseStage.BUYER and case.offered_at is not None:
        return case.offered_at + SILENT_AFTER
    if case.stage != CaseStage.CHECK or case.said_done_at is None:
        return None
    travels = shipment is not None and shipment.to_other_town and case.way == Way.ANOTHER_PIECE
    hours = (shipment.promised_hours or 0) if travels and shipment is not None else 0
    return case.said_done_at + timedelta(hours=hours) + SILENT_AFTER


def _due(now: datetime) -> Any:
    # Another piece for another town is on its way for as long as the first was.
    travels = func.make_interval(0, 0, 0, 0, func.coalesce(
        select(Shipment.promised_hours)
        .where(
            Shipment.seller_order_id == DisputeCase.seller_order_id, Shipment.to_other_town,
            DisputeCase.way == Way.ANOTHER_PIECE,
        )
        .correlate(DisputeCase)
        .scalar_subquery(),
        0,
    ))  # fmt: skip
    asked_again = and_(
        DisputeCase.asked_again_at.is_not(None),
        DisputeCase.asked_again_at <= now - (SILENT_AFTER - ASKED_AGAIN_AFTER),
    )
    not_yet = DisputeCase.asked_again_at.is_(None)
    # None: written by the program as it was before D-176, while the new one took its place.
    answer_due = func.coalesce(DisputeCase.answer_due_at, DisputeCase.created_at + ANSWER_WITHIN)
    return or_(
        and_(
            DisputeCase.stage == CaseStage.SHOP,
            or_(
                DisputeCase.problem_type.in_(STAFF_DECIDE),
                answer_due <= now,
                and_(DisputeCase.reminded_at.is_(None), answer_due <= now + REMINDED_BEFORE),
            ),
        ),
        and_(
            DisputeCase.stage == CaseStage.BUYER,
            or_(asked_again, and_(not_yet, DisputeCase.offered_at <= now - ASKED_AGAIN_AFTER)),
        ),
        and_(
            DisputeCase.stage == CaseStage.CHECK,
            or_(
                asked_again,
                and_(not_yet, DisputeCase.said_done_at + travels <= now - ASKED_AGAIN_AFTER),
            ),
        ),
        and_(DisputeCase.stage == CaseStage.DOING, DisputeCase.do_by <= now),
    )


def move_on(db: Session, now: datetime) -> int:
    """The scheduled `orders.move_problems_on` job: whoever said nothing in time is reminded or asked
    once more, and then the problem goes on without them. Each case in its own savepoint, as the
    parts that complete (D-060). Returns how many it moved."""
    due = db.execute(
        select(DisputeCase.id, DisputeCase.seller_order_id)
        .where(_due(now))
        .order_by(DisputeCase.seller_order_id)
        .limit(BATCH)
    ).all()
    moved = 0
    for case_id, part_id in due:
        try:
            with db.begin_nested():
                moved += _moves_on(db, case_id, part_id, now)
                db.execute(text("set constraints all immediate"))
        except Exception:
            logger.exception(
                "a problem could not go on; it is tried again on the next run",
                extra={"seller_order_id": str(part_id), "job": "orders.move_problems_on"},
            )
        finally:
            db.execute(text("set constraints all deferred"))
    return moved


def _moves_on(db: Session, case_id: uuid.UUID, part_id: uuid.UUID, now: datetime) -> bool:
    part = db.scalar(
        select(SellerOrder)
        .where(SellerOrder.id == part_id)
        .with_for_update(key_share=True, skip_locked=True)
        .execution_options(populate_existing=True)
    )
    # Looked at again with the lock: somebody may have acted since.
    case = db.scalar(
        select(DisputeCase)
        .where(DisputeCase.id == case_id, _due(now))
        .execution_options(populate_existing=True)
    )
    if part is None or case is None:
        return False
    order = service._parent(db, part)

    def with_staff(why: StaffWhy) -> None:
        _to_staff(db, part, case, why, now)
        service._notify_buyer(db, part, order, "order.problem_with_staff")
        service._notify_seller(db, part, order, "order.problem_with_staff_for_seller")

    if case.stage == CaseStage.SHOP and case.problem_type in STAFF_DECIDE:
        with_staff(StaffWhy.KIND)
    elif case.stage == CaseStage.SHOP:
        if (case.answer_due_at or case.created_at + ANSWER_WITHIN) <= now:
            with_staff(StaffWhy.NO_ANSWER)
        else:
            case.reminded_at = now
            db.flush()
            service._notify_seller(db, part, order, "order.problem_reminder_for_seller")
    elif case.stage == CaseStage.DOING:
        with_staff(StaffWhy.NOT_DONE)
    elif case.asked_again_at is None:
        case.asked_again_at = now
        db.flush()
        again = "offer" if case.stage == CaseStage.BUYER else "is_it_there"
        service._notify_buyer(db, part, order, f"order.problem_{again}_again")
    elif case.stage == CaseStage.BUYER:
        with_staff(StaffWhy.BUYER_SILENT)
    else:
        _end(
            db, part, case, done_by="time", actor_type=ActorType.SYSTEM, user_id=None, now=now
        )  # fmt: skip
    return True
