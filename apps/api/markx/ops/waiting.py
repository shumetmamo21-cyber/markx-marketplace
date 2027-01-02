"""What waits for MarkX's staff: the one place that counts it (D-146).

Each of `LISTS` is a page of the staff area, with the capability that opens it (C.4,
D-070), and says how many things wait there and since when the oldest does. The daily
message (`ops/staff_news.py`) and the staff area's first page ask here, so they never
differ. A member of staff gets the lists their role may open and no others.

Only what waits for staff counts, not everything a page shows: an application that waits
for the shop's papers waits for the shop. The most urgent list stands first.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import (
    ColumnElement,
    DateTime,
    and_,
    case,
    cast,
    exists,
    false,
    func,
    literal,
    or_,
    select,
    union_all,
)
from sqlalchemy.orm import Session, aliased

from markx.accounts.data_requests import OPEN as DATA_REQUEST_OPEN
from markx.accounts.models import (
    AccountInvitationKind,
    AccountRecoveryCode,
    DataRequest,
    RemovalStatus,
    StaffMember,
    TeamInvitation,
    TeamInvitationStatus,
    TelegramRemoval,
)
from markx.accounts.passwords import waits_for_approval
from markx.accounts.permissions import StaffCapability as Can
from markx.accounts.permissions import staff_can
from markx.billing.models import BillClaim, BillStatus, SellerBill
from markx.catalog.models import Product, ProductRequest, ProductStatus
from markx.delivery.models import DeliveryMode, Shipment, ShipmentStatus
from markx.offers import reminders
from markx.offers.models import Offer
from markx.ops.models import OpsAlert
from markx.orders import desk, paying, received
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import (
    DigitalPayment,
    Order,
    ReceivedAnswer,
    ReceivedQuestion,
    SellerOrder,
    SellerOrderStatus,
)
from markx.posts.models import BroughtChannel, ChannelState
from markx.questions.models import ProductQuestion
from markx.search.requests import waits_for_a_call
from markx.sellers import opening
from markx.sellers.models import Seller, SellerMember, Store
from markx.sellers.selectors import check_is_due, new_paper_since, waits_for_review
from markx.teams.service import of_someone_who_can_join
from markx.trust.models import (
    CaseStage,
    DisputeCase,
    Report,
    ReportStatus,
    ReportTarget,
    Review,
    ReviewStatus,
)
from markx.worker.models import ScheduledJob


@dataclass(frozen=True, slots=True)
class Waits:
    count: int
    since: datetime | None  # the oldest; None when nobody can say
    # Of these, how many are the reader's own (their shop, order, words or account):
    # another member of staff decides about them (D-098).
    own: int = 0


Counter = Callable[[Session, datetime, uuid.UUID], Waits]


@dataclass(frozen=True, slots=True)
class StaffList:
    key: str
    # The page under /admin, and who may open it: any of these.
    path: str
    capabilities: tuple[Can, ...]
    count: Counter


def _waits(db: Session, query: Any) -> Waits:
    count, since, own = db.execute(query).one()
    return Waits(int(count or 0), since, int(own or 0))


def _mine(user_id: uuid.UUID, seller: Any, buyer: Any = None) -> ColumnElement[bool]:
    """The reader belongs to that shop, or placed that order (as `trust/conflict.py`)."""
    member = exists().where(
        SellerMember.seller_id == seller,
        SellerMember.user_id == user_id,
        SellerMember.is_active,
    )
    return member if buyer is None else or_(member, buyer == user_id)


def _my_account(user_id: uuid.UUID, account: Any) -> ColumnElement[bool]:
    """The reader's own account, or somebody's who works in the same shop."""
    colleague = aliased(SellerMember)
    return or_(
        account == user_id,
        exists().where(
            colleague.user_id == account,
            colleague.is_active,
            _mine(user_id, colleague.seller_id),
        ),
    )


def _simple(since: Any, *where: Any, own: ColumnElement[bool] | None = None) -> Any:
    return select(
        func.count(), func.min(since), func.count().filter(own) if own is not None else literal(0)
    ).where(*where)


def _problems(db: Session, now: datetime, user_id: uuid.UUID) -> Waits:
    """The three kinds that the page "Problems" shows (`orders.selectors`)."""
    part = select(SellerOrder.seller_id, Order.buyer_user_id).join(
        Order, Order.id == SellerOrder.order_id
    )
    rows = union_all(
        # Only what shop and buyer do not settle themselves (D-176).
        part.add_columns(DisputeCase.staff_since.label("since"))
        .join(DisputeCase, DisputeCase.seller_order_id == SellerOrder.id)
        .where(DisputeCase.stage == CaseStage.STAFF),
        part.add_columns(DigitalPayment.problem_reported_at.label("since"))
        .join(DigitalPayment, DigitalPayment.seller_order_id == SellerOrder.id)
        # One that staff have looked at waits for the shop again, for a while (D-135).
        .where(
            paying.waiting_for_staff(),
            or_(
                DigitalPayment.looked_at.is_(None),
                DigitalPayment.looked_at < now - paying.LOOK_AGAIN_AFTER,
            ),
        ),
        part.add_columns(func.min(ReceivedQuestion.answered_at).label("since"))
        .join(ReceivedQuestion, ReceivedQuestion.seller_order_id == SellerOrder.id)
        .where(
            received.waiting_for_staff(),
            ReceivedQuestion.answer == ReceivedAnswer.YES,
            ReceivedQuestion.decision.is_(None),
        )
        .group_by(SellerOrder.id, Order.id),
    ).subquery()
    own = _mine(user_id, rows.c.seller_id, rows.c.buyer_user_id)
    return _waits(db, select(func.count(), func.min(rows.c.since), func.count().filter(own)))


def _orders(db: Session, now: datetime, _user: uuid.UUID) -> Waits:
    """What stands under "Needs somebody" on the orders desk (D-165)."""
    count, since = desk.how_many_need_somebody(db, now)
    return Waits(count, since)


def _alerts(db: Session, _now: datetime, _user: uuid.UUID) -> Waits:
    return _waits(db, _simple(OpsAlert.first_seen_at, OpsAlert.resolved_at.is_(None)))


def _applications(db: Session, _now: datetime, user_id: uuid.UUID) -> Waits:
    return _waits(
        db,
        _simple(
            Seller.submitted_at,
            waits_for_review(),
            own=_mine(user_id, Seller.id),
        ),
    )


def _accounts(db: Session, now: datetime, user_id: uuid.UUID) -> Waits:
    """What waits on the page of accounts: a lost Telegram account to take off, and a
    recovery code that a second member of staff must approve (P-119-21)."""
    rows = union_all(
        select(
            TelegramRemoval.asked_at.label("since"),
            # Whoever checked it first may not approve it either.
            or_(
                func.coalesce(TelegramRemoval.checked_by_user_id == user_id, false()),
                _my_account(user_id, TelegramRemoval.user_id),
            ).label("own"),
        ).where(TelegramRemoval.status == RemovalStatus.WAITING_FOR_STAFF),
        select(
            AccountRecoveryCode.created_at.label("since"),
            or_(
                AccountRecoveryCode.issued_by_user_id == user_id,
                _my_account(user_id, AccountRecoveryCode.user_id),
            ).label("own"),
        ).where(waits_for_approval(now)),
    ).subquery()
    return _waits(db, select(func.count(), func.min(rows.c.since), func.count().filter(rows.c.own)))


def _data_requests(db: Session, _now: datetime, user_id: uuid.UUID) -> Waits:
    return _waits(
        db,
        _simple(
            DataRequest.created_at, DataRequest.status == DATA_REQUEST_OPEN,
            own=DataRequest.user_id == user_id,
        ),
    )  # fmt: skip


def _reports(db: Session, _now: datetime, user_id: uuid.UUID) -> Waits:
    """One's own: about one's shop, about a review one wrote, or reported by oneself."""

    def about(
        kind: ReportTarget, table: Any, own: ColumnElement[bool], *also: ReportTarget
    ) -> ColumnElement[bool]:
        return Report.target_type.in_((kind, *also)) & exists().where(
            table.id == Report.target_id, own
        )

    shop = func.coalesce(Product.owner_seller_id, Product.proposed_by_seller_id)
    own = or_(
        Report.reporter_user_id == user_id,
        about(ReportTarget.OFFER, Offer, _mine(user_id, Offer.seller_id)),
        about(ReportTarget.STORE, Store, _mine(user_id, Store.seller_id)),
        about(
            ReportTarget.REVIEW,
            Review,
            _mine(user_id, Review.seller_id, Review.buyer_user_id),
            ReportTarget.REVIEW_WRITER,
        ),
        # Of a buyer: about an order, of one's shop or one's own (D-216).
        about(
            ReportTarget.BUYER,
            SellerOrder,
            or_(
                _mine(user_id, SellerOrder.seller_id),
                exists().where(Order.id == SellerOrder.order_id, Order.buyer_user_id == user_id),
            ),
        ),
        about(
            ReportTarget.QUESTION,
            ProductQuestion,
            _mine(user_id, ProductQuestion.seller_id, ProductQuestion.asker_user_id),
            ReportTarget.QUESTION_WRITER,
        ),
        about(ReportTarget.PRODUCT, Product, _mine(user_id, shop)),
    )
    return _waits(db, _simple(Report.created_at, Report.status == ReportStatus.OPEN, own=own))


def _to_call(db: Session, _now: datetime, _user: uuid.UUID) -> Waits:
    return _waits(db, _simple(ProductRequest.created_at, waits_for_a_call()))


def _shops_to_call(db: Session, now: datetime, _user: uuid.UUID) -> Waits:
    count, since = reminders.how_many_to_call(db, now)
    return Waits(count, since)


_TO_SEND = (SellerOrderStatus.CONFIRMED, SellerOrderStatus.READY)


def _dispatch(db: Session, now: datetime, user_id: uuid.UUID) -> Waits:
    """A partner courier's parcels, which staff send, and those that a shop's own rider
    brings late, which staff chase (J.9). The others wait for their shop. What is made to order
    and not packed yet is not late before the day that its shop has named is over (D-170)."""
    since = func.coalesce(SellerOrder.ready_at, SellerOrder.confirmed_at)
    late = case(
        (
            and_(SellerOrder.ready_at.is_(None), SellerOrder.ready_by.is_not(None)),
            SellerOrder.ready_by < now.astimezone(ADDIS_ABABA).date(),
        ),
        # Without the days on which the shop was closed (D-171).
        else_=or_(
            false(),
            *[
                and_(
                    Shipment.promised_hours == hours,
                    since < opening.hours_ago(db, now, hours, SellerOrder.seller_id),
                )
                for hours in db.scalars(
                    select(Shipment.promised_hours)
                    .join(SellerOrder, SellerOrder.id == Shipment.seller_order_id)
                    .where(SellerOrder.status.in_(_TO_SEND), Shipment.promised_hours.is_not(None))
                    .distinct()
                )
                if hours is not None
            ],
        ),
    )
    own = _mine(user_id, SellerOrder.seller_id, Order.buyer_user_id)
    return _waits(
        db,
        select(func.count(), func.min(since), func.count().filter(own))
        .select_from(SellerOrder)
        .join(Order, Order.id == SellerOrder.order_id)
        .join(Shipment, Shipment.seller_order_id == SellerOrder.id)
        .where(
            SellerOrder.status.in_(_TO_SEND),
            Shipment.status.in_((ShipmentStatus.PENDING, ShipmentStatus.READY)),
            Shipment.mode != DeliveryMode.SHOP_COLLECTION,
            or_(Shipment.mode == DeliveryMode.PARTNER_COURIER, late),
        ),
    )


def _bills(db: Session, _now: datetime, user_id: uuid.UUID) -> Waits:
    """Drafts, which staff look at and send."""
    return _waits(
        db,
        _simple(
            SellerBill.created_at, SellerBill.status == BillStatus.DRAFT,
            own=_mine(user_id, SellerBill.seller_id),
        ),
    )  # fmt: skip


def _bill_claims(db: Session, _now: datetime, user_id: uuid.UUID) -> Waits:
    """Shops that say they have paid their bill: staff look whether the money came (D-175)."""
    return _waits(
        db,
        _simple(
            BillClaim.created_at, BillClaim.bill_id == SellerBill.id,
            BillClaim.answered_at.is_(None), BillClaim.replaced_at.is_(None),
            own=_mine(user_id, SellerBill.seller_id),
        ),
    )  # fmt: skip


def _reviews(db: Session, _now: datetime, user_id: uuid.UUID) -> Waits:
    return _waits(
        db,
        _simple(
            Review.created_at, Review.moderation_status == ReviewStatus.HELD,
            own=_mine(user_id, Review.seller_id, Review.buyer_user_id),
        ),
    )  # fmt: skip


def _proposals(db: Session, _now: datetime, user_id: uuid.UUID) -> Waits:
    return _waits(
        db,
        _simple(
            Product.created_at, Product.status == ProductStatus.PENDING_REVIEW,
            own=or_(
                _mine(user_id, Product.proposed_by_seller_id),
                _mine(user_id, Product.owner_seller_id),
            ),
        ),
    )  # fmt: skip


def _yearly_checks(db: Session, now: datetime, user_id: uuid.UUID) -> Waits:
    """Shops whose yearly check is due, and those that sent a new paper, a renewed licence say, which
    waits for MarkX (blueprint D.3, AD-01; D-195)."""
    today = now.astimezone(ADDIS_ABABA).date()
    due = func.timezone("Africa/Addis_Ababa", cast(Seller.recheck_due_on, DateTime))
    since = func.least(case((Seller.recheck_due_on <= today, due)), new_paper_since())
    return _waits(
        db,
        _simple(since, check_is_due(today), own=_mine(user_id, Seller.id)),
    )


def _asked_for(db: Session, _now: datetime, _user: uuid.UUID) -> Waits:
    return _waits(db, _simple(ProductRequest.created_at, ProductRequest.answer.is_(None)))


def _new_staff(db: Session, now: datetime, user_id: uuid.UUID) -> Waits:
    """Somebody accepted the reader's own invitation to the staff: only they confirm it.
    Not one whose account was blocked since, or who joined the staff through another
    invitation: nobody can confirm those (D-155)."""
    return _waits(
        db,
        _simple(
            TeamInvitation.accepted_at,
            TeamInvitation.kind == AccountInvitationKind.STAFF,
            TeamInvitation.status == TeamInvitationStatus.ACCEPTED,
            TeamInvitation.created_by_user_id == user_id,
            TeamInvitation.expires_at > now,
            of_someone_who_can_join(),
            ~exists().where(StaffMember.user_id == TeamInvitation.accepted_by_user_id),
        ),
    )


# PROVISIONAL (P-146-5): what is urgent. A buyer or a shop who waits for a decision stands
# before what only grows better with an answer.
def _channels(db: Session, now: datetime, user_id: uuid.UUID) -> Waits:
    """Shops whose posts come from a channel that another shop brings posts of too."""
    return _waits(
        db,
        _simple(
            BroughtChannel.held_at, BroughtChannel.state == ChannelState.HELD,
            own=_mine(user_id, BroughtChannel.seller_id),
        ),
    )  # fmt: skip


LISTS: tuple[StaffList, ...] = (
    StaffList("problems", "problems", (Can.HANDLE_CASES,), _problems),
    # PROVISIONAL (P-165-3): right after a problem, before everything that waits for no buyer.
    StaffList("orders", "orders", (Can.FIND_ORDERS,), _orders),
    StaffList("alerts", "ops", (Can.FIND_ORDERS,), _alerts),
    StaffList("applications", "sellers", (Can.REVIEW_SELLERS,), _applications),
    StaffList("dispatch", "dispatch", (Can.INTERVENE_IN_ORDERS,), _dispatch),
    # PROVISIONAL (P-175-6): after what buyers and new shops wait for, before everything else.
    StaffList("bill_claims", "bills?status=told", (Can.APPROVE_MONEY,), _bill_claims),
    StaffList("removals", "accounts", (Can.HANDLE_CASES,), _accounts),
    StaffList("data_requests", "data-requests", (Can.HANDLE_CASES,), _data_requests),
    StaffList("reports", "reports", (Can.MODERATE_REVIEWS,), _reports),
    # Before anything more of these goods goes on sale (D-210).
    StaffList("channels", "channels", (Can.MODERATE_LISTINGS,), _channels),
    StaffList("shops_to_call", "shops-to-call", (Can.HANDLE_CASES,), _shops_to_call),
    StaffList("to_call", "asked-for?status=to_call", (Can.HANDLE_CASES,), _to_call),
    StaffList("bills", "bills?status=draft", (Can.APPROVE_MONEY,), _bills),
    StaffList("new_staff", "staff", (Can.MANAGE_STAFF_AND_SETTINGS,), _new_staff),
    # PROVISIONAL (P-195-1): after what people wait for, before the suggestions.
    StaffList("yearly_checks", "sellers?show=check", (Can.REVIEW_SELLERS,), _yearly_checks),
    StaffList("proposals", "catalog", (Can.CURATE_CATALOGUE,), _proposals),
    StaffList("reviews", "reviews", (Can.MODERATE_REVIEWS,), _reviews),
    StaffList("asked_for", "asked-for", (Can.HANDLE_CASES, Can.CURATE_CATALOGUE), _asked_for),
)


@dataclass(frozen=True, slots=True)
class Waiting:
    key: str
    path: str
    count: int
    since: date | None  # the day in Addis Ababa
    own: int


def may_open(role: str, one: StaffList) -> bool:
    return any(staff_can(role, capability) for capability in one.capabilities)


def what_waits(db: Session, now: datetime, *, user_id: uuid.UUID, role: str) -> list[Waiting]:
    """The lists this member of staff may open and that have something in them, the most
    urgent first."""
    found = []
    for one in LISTS:
        if not may_open(role, one):
            continue
        waits = one.count(db, now, user_id)
        if waits.count:
            since = waits.since.astimezone(ADDIS_ABABA).date() if waits.since else None
            found.append(Waiting(one.key, one.path, waits.count, since, waits.own))
    return found


def being_settled(db: Session) -> int:
    """Problems that shop and buyer settle themselves (D-176): they need nobody, and staff know of them."""
    return int(
        db.scalar(
            select(func.count())
            .select_from(DisputeCase)
            .where(DisputeCase.stage.not_in([CaseStage.STAFF, CaseStage.DONE]))
        )
        or 0
    )


# PROVISIONAL (P-212-1): jobs run every few seconds, so this long a silence is none of its pauses.
WORKER_QUIET = timedelta(minutes=5)


def worker_quiet_since(db: Session, now: datetime) -> datetime | None:
    """The moment of the last job that was done, when that is longer ago; before the first one None."""
    last = db.scalar(select(func.max(ScheduledJob.last_succeeded_at)))
    return last if last is not None and now - last > WORKER_QUIET else None
