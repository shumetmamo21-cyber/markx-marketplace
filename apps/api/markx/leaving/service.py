"""Deleting the own account, and an order made without an account (D-204).

**Whoever asks** (`ask`) gives the password, or has signed in a moment ago. For `WAIT` it can be
called back (`call_back`) with one press; until then nothing is gone, and no new order can be made.
Then a job does it (`do_due`).

**Not while something is open** (`stands_in_the_way`): an order, a problem or a bill; not for the
only owner of a shop that is not closed, and not for MarkX's staff. It is looked at when somebody
asks and again when the time has come: what was opened in between is finished first.

**What goes** (`_forget_person`): the name, the numbers, the email, Telegram, the addresses with
their places and photos, what was searched, the sign-ins, the messages, the phones with news, and
who asked a question or reported something. A review stays without anybody behind it. Of every
order the name, the number, the place and the words that the buyer wrote go. PROVISIONAL (P-204-2):
those words, and the photos of a problem, go as well.

**What stays, without a name and number:** orders, bills, payments and the record of what was done;
of a shop that this person closed, what its bills were made out to, and its papers (P-204-3).

**After a backup was brought back** the same is done again (`again`): the backup service keeps a
list of what was deleted beside the backups (`markx.backup.gone`).
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import (
    ARRAY,
    Select,
    Text,
    and_,
    case,
    cast,
    delete,
    exists,
    func,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session as DbSession
from sqlalchemy.orm import aliased

from markx.accounts import passwords
from markx.accounts.models import (
    AccountDeletion,
    AccountInvitation,
    AccountRecoveryCode,
    Address,
    DataRequest,
    EmailLink,
    GoogleSignIn,
    KnownBrowser,
    OtpChallenge,
    OtpLock,
    RemovalStatus,
    Session,
    StaffMember,
    TelegramAppVisit,
    TelegramLinkToken,
    TelegramRemoval,
    TelegramSignIn,
    User,
    UserStatus,
)
from markx.analytics.models import AnalyticsEvent
from markx.audit.service import Actor, record_by
from markx.billing import service as billing
from markx.catalog.models import ProductRequest
from markx.core import ratelimit
from markx.core.brand import BRAND
from markx.core.errors import Conflict, PermissionDenied
from markx.core.storage import get_private_storage
from markx.kept import service as kept
from markx.kept.service import OVER
from markx.notifications import security, step_texts, steps
from markx.notifications import service as notifications
from markx.notifications.models import (
    EmailRecord,
    Notification,
    Outbox,
    Phone,
    SmsMessage,
)
from markx.notifications.sms import phone_reference
from markx.ops.models import StaffNotice, StaffNoticeEvent
from markx.orders.models import (
    Cart,
    DigitalPayment,
    KeptOrder,
    NumberProof,
    Order,
    OrderItem,
    OrderStatusEvent,
    SellerOrder,
    SellerOrderStatus,
)
from markx.orders.number import number_ref
from markx.posts.models import (
    BroughtChannel,
    BroughtFor,
    BroughtMessage,
    BroughtPhoto,
    BroughtPost,
    BroughtTerms,
)
from markx.questions.models import ProductQuestion
from markx.saying_no.models import BuyerRefusal, HiddenShop, HiddenWriter
from markx.search.models import SearchQuery
from markx.sellers import service as sellers
from markx.sellers.models import (
    BuyerPaymentAccount,
    Seller,
    SellerInvitation,
    SellerMember,
    SellerPayoutAccount,
    SellerRole,
    SellerStatus,
    Store,
)
from markx.trust.models import CaseStatus, DisputeCase, DisputeMessage, Report

logger = logging.getLogger(__name__)

# The founder's seven days (D-204).
WAIT = timedelta(days=7)
# What was written in the same moment by a page that was still open is looked for once more.
LOOK_AGAIN = timedelta(hours=3)
# PROVISIONAL (P-204-1): an order that is completed and, as its shop says, not paid is open for so
# long. A shop that never writes a payment down keeps nobody for ever.
NOT_PAID_YET = timedelta(days=30)
TOPIC_FILES = "files.gone"
GONE = "—"
# Of the copy of the address that every order keeps: who, where to call, and the way to the door.
OF_THE_PERSON = (
    "recipient_name", "phone", "phone2", "landmark", "latitude", "longitude", "driver_notes",
    "gate_photo_id", "address_id",
)  # fmt: skip
NAMED = 20


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(slots=True)
class InTheWay:
    """What must be done first."""

    staff: bool = False
    orders: list[dict[str, Any]] = field(default_factory=list)
    problems: list[dict[str, Any]] = field(default_factory=list)
    bills: list[dict[str, Any]] = field(default_factory=list)
    shops: list[dict[str, Any]] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.staff or self.orders or self.problems or self.bills or self.shops)


def _orders_in_the_way(db: DbSession, found: InTheWay, whose: Any, now: datetime) -> None:
    is_open = or_(
        SellerOrder.status.not_in(OVER),
        and_(
            SellerOrder.status == SellerOrderStatus.COMPLETED,
            SellerOrder.paid_at.is_(None),
            SellerOrder.completed_at > now - NOT_PAID_YET,
        ),
    )
    for column, where in (
        ("orders", is_open),
        (
            "problems",
            exists().where(
                DisputeCase.seller_order_id == SellerOrder.id,
                DisputeCase.status != CaseStatus.RESOLVED.value,
            ),
        ),
    ):
        rows = db.execute(
            select(Order.id, Order.code)
            .join(SellerOrder, SellerOrder.order_id == Order.id)
            .where(whose, where)
            .group_by(Order.id)
            .order_by(Order.created_at, Order.id)
            .limit(NAMED)
        ).all()
        setattr(found, column, [{"id": row.id, "code": row.code} for row in rows])


def _alone_owned(user_id: uuid.UUID) -> Select[uuid.UUID]:
    """Every shop, a closed one too, whose only owner this is."""
    other = aliased(SellerMember)
    return select(SellerMember.seller_id).where(
        SellerMember.user_id == user_id,
        SellerMember.role == SellerRole.OWNER.value,
        SellerMember.is_active,
        ~exists().where(
            other.seller_id == SellerMember.seller_id,
            other.user_id != user_id,
            other.role == SellerRole.OWNER.value,
            other.is_active,
        ),
    )


def stands_in_the_way(db: DbSession, user_id: uuid.UUID, now: datetime) -> InTheWay:
    found = InTheWay()
    found.staff = bool(
        db.scalar(select(exists().where(StaffMember.user_id == user_id, StaffMember.is_active)))
    )
    _orders_in_the_way(db, found, Order.buyer_user_id == user_id, now)
    owned = list(db.scalars(_alone_owned(user_id)))
    if owned:
        found.shops = [
            {"id": row.id, "name": row.trade_name}
            for row in db.execute(
                select(Seller.id, Seller.trade_name)
                .where(Seller.id.in_(owned), Seller.status != SellerStatus.CLOSED.value)
                .order_by(Seller.created_at, Seller.id)
            )
        ]
        # A problem about something that this shop sold before it closed.
        rows = db.execute(
            select(SellerOrder.id, Order.code, SellerOrder.seller_id)
            .join(Order, Order.id == SellerOrder.order_id)
            .join(DisputeCase, DisputeCase.seller_order_id == SellerOrder.id)
            .where(
                SellerOrder.seller_id.in_(owned), DisputeCase.status != CaseStatus.RESOLVED.value
            )
            .order_by(DisputeCase.created_at, SellerOrder.id)
            .limit(NAMED)
        ).all()
        found.problems += [
            {"id": row.id, "code": row.code, "seller_id": row.seller_id} for row in rows
        ]
        owed = billing.owed_by(db, user_id, now)
        found.bills = [{"id": bill.id, "seller_id": bill.seller_id} for bill in owed.bills]
        # Fees that are on no bill yet, and a bill that waits to be sent, come to somebody too.
        found.bills += [
            {"id": None, "seller_id": shop}
            for shop in owned
            if all(bill["seller_id"] != shop for bill in found.bills)
            and (billing.not_billed_yet(db, shop, now) > 0 or billing.draft_waits(db, shop))
        ]
    return found


def open_one(
    db: DbSession, *, user_id: uuid.UUID | None = None, order_id: uuid.UUID | None = None
) -> AccountDeletion | None:
    """The one that was not called back: it waits, or it is done."""
    whose = (
        AccountDeletion.user_id == user_id
        if user_id is not None
        else AccountDeletion.order_id == order_id
    )
    return db.scalar(select(AccountDeletion).where(whose, AccountDeletion.called_back_at.is_(None)))


# -- an account ------------------------------------------------------------------------------------


def _hold(db: DbSession, user_id: uuid.UUID) -> User:
    """The cart, then the account: the order in which a checkout takes them."""
    db.execute(select(Cart.id).where(Cart.user_id == user_id).with_for_update())
    return db.execute(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()


def ask(db: DbSession, user: User, session: Session, actor: Actor) -> AccountDeletion:
    """The page asks for the password, or a new sign-in, as before every important step (D-190)."""
    passwords._require_customer_session(session)
    now = _now()
    user = _hold(db, user.id)
    already = open_one(db, user_id=user.id)
    if already is not None:
        return already
    _refuse(stands_in_the_way(db, user.id, now))
    passwords.refuse_unproved(user, session, now)
    row = AccountDeletion(user_id=user.id, asked_at=now, goes_at=now + WAIT)
    db.add(row)
    db.flush()
    record_by(db, actor, "account.deletion_asked", "user", user.id)
    security.tell(db, user, security.DELETION_ASKED, {"days": WAIT.days})
    return row


def _refuse(found: InTheWay) -> None:
    if found.staff:
        raise PermissionDenied(
            "staff_account_stays",
            f"This is the account of a member of {BRAND} staff. A super administrator switches the "
            "staff role off first.",
        )
    if found:
        raise Conflict(
            "something_is_open",
            "Something is still open. Finish it first; the page says what.",
        )


def call_back(db: DbSession, user: User, actor: Actor) -> None:
    user = _hold(db, user.id)
    row = open_one(db, user_id=user.id)
    if row is None or row.done_at is not None:
        return
    row.called_back_at = _now()
    db.flush()
    record_by(db, actor, "account.deletion_called_back", "user", user.id)
    security.tell(db, user, security.DELETION_CALLED_BACK)


# -- an order without an account -------------------------------------------------------------------


def _hold_order(db: DbSession, order_id: uuid.UUID) -> Order:
    return db.execute(
        select(Order)
        .where(Order.id == order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()


def in_the_way_of_order(db: DbSession, order_id: uuid.UUID, now: datetime) -> InTheWay:
    found = InTheWay()
    _orders_in_the_way(db, found, Order.id == order_id, now)
    return found


def ask_for_order(db: DbSession, order: Order) -> AccountDeletion:
    """By the order's own link, which is all that a guest has."""
    ratelimit.hit(f"leaving:order:{order.id}", 10, timedelta(hours=1))
    order = _hold_order(db, order.id)
    already = open_one(db, order_id=order.id)
    if already is not None:
        return already
    now = _now()
    _refuse(in_the_way_of_order(db, order.id, now))
    row = AccountDeletion(order_id=order.id, asked_at=now, goes_at=now + WAIT)
    db.add(row)
    db.flush()
    record_by(db, Actor.system(), "order.deletion_asked", "order", order.id)
    # Whoever has the link can ask for it: the buyer hears of it where they wanted the news.
    kept.tell_whoever_keeps(db, order, kept.LEAVING, None, now=now)
    return row


def call_back_for_order(db: DbSession, order: Order) -> None:
    ratelimit.hit(f"leaving:order:{order.id}", 10, timedelta(hours=1))
    order = _hold_order(db, order.id)
    row = open_one(db, order_id=order.id)
    if row is None or row.done_at is not None:
        return
    row.called_back_at = _now()
    db.flush()
    record_by(db, Actor.system(), "order.deletion_called_back", "order", order.id)


# -- doing it --------------------------------------------------------------------------------------


def do_due(db: DbSession, now: datetime) -> int:
    """The worker's job. One that something still stands in the way of waits for the next time."""
    rows = db.execute(
        select(AccountDeletion.id, AccountDeletion.user_id, AccountDeletion.order_id)
        .where(
            AccountDeletion.called_back_at.is_(None),
            AccountDeletion.goes_at <= now,
            or_(AccountDeletion.done_at.is_(None), AccountDeletion.done_at > now - LOOK_AGAIN),
        )
        .order_by(AccountDeletion.goes_at, AccountDeletion.id)
    ).all()
    done = 0
    broken: Exception | None = None
    for one in rows:
        # One that goes wrong keeps nobody else waiting, and is not hidden: once it is alone, the job
        # itself fails, and MarkX is told.
        try:
            with db.begin_nested():
                done += _do(db, one.id, one.user_id, one.order_id, now)
        except Exception as exc:
            logger.exception("a deletion went wrong", extra={"deletion": str(one.id)})
            broken = broken or exc
    _forget_shops(db, _closed_since(db))
    if broken is not None and not done:
        raise broken
    return done


def _do(
    db: DbSession,
    deletion_id: uuid.UUID,
    user_id: uuid.UUID | None,
    order_id: uuid.UUID | None,
    now: datetime,
) -> int:
    """Under the same locks as `ask` and `call_back`: whichever comes first counts."""
    if user_id is not None and _hold(db, user_id).status == UserStatus.BLOCKED:
        # Whoever MarkX has shut out does not come back as somebody new: it waits until they may
        # sign in again (P-204-5).
        return 0
    if user_id is None:
        assert order_id is not None
        _hold_order(db, order_id)
    row = db.execute(
        select(AccountDeletion)
        .where(AccountDeletion.id == deletion_id)
        .execution_options(populate_existing=True)
    ).scalar_one()
    if row.called_back_at is not None:
        return 0
    first = row.done_at is None
    if first and (
        stands_in_the_way(db, user_id, now)
        if user_id is not None
        else in_the_way_of_order(db, row.order_id, now)  # type: ignore[arg-type]
    ):
        return 0
    _forget(db, row, now)
    if not first:
        return 0
    row.done_at = now
    kind = "account" if user_id is not None else "order"
    record_by(
        db, Actor.system(), f"{kind}.deleted", "user" if user_id is not None else "order",
        user_id or order_id or "",
    )  # fmt: skip
    return 1


def again(db: DbSession, lines: Iterable[dict[str, Any]]) -> int:
    """After an older backup was brought back: whatever was deleted since it was made is deleted
    again, whatever stands in the way of it there. What the backup does not know is passed over."""
    done = 0
    now = _now()
    for line in lines:
        user_id = uuid.UUID(line["user_id"]) if line.get("user_id") else None
        order_id = uuid.UUID(line["order_id"]) if line.get("order_id") else None
        there: User | Order | None = (
            db.get(User, user_id) if user_id is not None else db.get(Order, order_id)
        )
        if there is None:
            continue
        if user_id is not None:
            _hold(db, user_id)
        else:
            _hold_order(db, there.id)
        row = open_one(db, user_id=user_id, order_id=order_id)
        if row is not None and row.done_at is not None:
            continue
        moment = datetime.fromisoformat(line["done_at"])
        if row is None:
            row = AccountDeletion(user_id=user_id, order_id=order_id, asked_at=moment)
            db.add(row)
        # Not before now is it done here; and it was due when it was done there.
        row.goes_at = min(moment, now)
        db.flush()
        if user_id is not None:
            _shut_shops_with_nobody(db, user_id, now)
        _forget(db, row, now)
        row.done_at = now
        record_by(
            db, Actor.system(),
            "account.deleted_again" if user_id is not None else "order.deleted_again",
            "user" if user_id is not None else "order", there.id,
        )  # fmt: skip
        db.commit()
        done += 1
    return done


def _shut_shops_with_nobody(db: DbSession, user_id: uuid.UUID, now: datetime) -> None:
    """A backup from before its owner closed a shop: it was closed, so it does not sell again. One
    that has open orders there is stopped instead, and MarkX's staff look after them."""
    for shop in db.scalars(_alone_owned(user_id)).all():
        seller = db.get_one(Seller, shop)
        if seller.status == SellerStatus.CLOSED.value:
            continue
        try:
            with db.begin_nested():
                sellers.close_seller(db, Actor.system(), seller)
        except Conflict:
            before = seller.status
            seller.status = SellerStatus.SUSPENDED
            seller.suspended_at = seller.suspended_at or now
            record_by(
                db, Actor.system(), "seller.suspend", "seller", seller.id,
                before={"status": str(before)}, after={"status": SellerStatus.SUSPENDED.value},
            )  # fmt: skip
    db.flush()


def _forget(db: DbSession, row: AccountDeletion, now: datetime) -> None:
    db.flush()
    if row.user_id is not None:  # an address points at its photo
        _run(db, delete(Address).where(Address.user_id == row.user_id))
    # First what only the database's own function may touch: it looks once more whether it is due.
    files = list(db.scalars(select(func.markx_forget(row.id))))
    for start in range(0, len(files), 100):
        notifications.enqueue(db, TOPIC_FILES, {"keys": files[start : start + 100]})
    whose = Order.id == row.order_id if row.order_id else Order.buyer_user_id == row.user_id
    _forget_orders(db, select(Order.id).where(whose), now)
    if row.user_id is not None:
        _forget_person(db, db.get_one(User, row.user_id), now)
    db.flush()
    db.expire_all()


def files_are_gone(db: DbSession, row: Outbox) -> None:
    """The worker's handler: the photos themselves. One that is not there is no error."""
    store = get_private_storage()
    for key in row.payload["keys"]:
        store.delete(str(key))


def _run(db: DbSession, *statements: Any) -> None:
    for statement in statements:
        db.execute(statement.execution_options(synchronize_session=False))


def _forget_orders(db: DbSession, which: Select[uuid.UUID], now: datetime) -> None:
    parts = select(SellerOrder.id).where(SellerOrder.order_id.in_(which))
    cases = select(DisputeCase.id).where(DisputeCase.seller_order_id.in_(parts))
    snapshot = Order.address_snapshot.op("-", return_type=JSONB)(
        cast(list(OF_THE_PERSON), ARRAY(Text))
    )
    _run(
        db,
        # That a shop took no more orders from whoever placed one of them (D-216).
        delete(BuyerRefusal).where(BuyerRefusal.seller_order_id.in_(parts)),
        # A number that was confirmed in Telegram for one of them (D-208).
        delete(NumberProof).where(
            NumberProof.phone.in_(
                select(Order.address_snapshot["phone"].astext).where(Order.id.in_(which))
            )
        ),
        update(OrderItem)
        .where(OrderItem.seller_order_id.in_(parts), OrderItem.buyer_note.is_not(None))
        .values(buyer_note=None),
        update(DisputeCase).where(DisputeCase.id.in_(cases)).values(description=GONE),
        update(DisputeMessage)
        .where(DisputeMessage.case_id.in_(cases), DisputeMessage.author_type == "buyer")
        .values(body=GONE),
        # What the buyer wrote when the shop did not see the money (D-132), and why they cancelled.
        update(DigitalPayment)
        .where(DigitalPayment.seller_order_id.in_(parts), DigitalPayment.problem_text.is_not(None))
        .values(problem_text=GONE),
        update(SellerOrder)
        .where(
            SellerOrder.id.in_(parts),
            SellerOrder.status == SellerOrderStatus.CANCELLED,
            SellerOrder.closed_reason.not_in(("cancelled_by_buyer", "cancelled_late")),
            exists().where(
                OrderStatusEvent.seller_order_id == SellerOrder.id,
                OrderStatusEvent.actor_type == "buyer",
                OrderStatusEvent.to_status == SellerOrderStatus.CANCELLED.value,
            ),
        )
        .values(closed_reason="cancelled_by_buyer"),
        update(KeptOrder)
        .where(KeptOrder.order_id.in_(which), KeptOrder.forgotten_at.is_(None))
        .values(
            telegram_id=None, phone_id=None, email=None, email_ref=None, address_refs=[],
            forgotten_at=now,
        ),
        update(Order)
        .where(Order.id.in_(which))
        .values(
            address_snapshot=snapshot, guest_phone=None, guest_network_hash=None,
            guest_browser_hash=None, buyer_network_hash=None, browser_hash=None,
            confirmed_phone_hash=None,
            forgotten_at=func.coalesce(Order.forgotten_at, now),
        ),
    )  # fmt: skip


def _leave_the_teams(db: DbSession, user: User, now: datetime) -> None:
    """A shop that goes on hears of it, and names this person nowhere any more."""
    actor = Actor(type="user", user_id=user.id)
    for member in db.scalars(
        select(SellerMember).where(SellerMember.user_id == user.id, SellerMember.is_active)
    ):
        member.is_active, member.removed_at, member.removed_by_user_id = False, now, user.id
        seller = db.get_one(Seller, member.seller_id)
        if seller.status != SellerStatus.CLOSED.value:
            steps.tell_the_owner(db, actor, seller, step_texts.LEFT, role=member.role)
    db.flush()


def _forget_shops(db: DbSession, shops: list[uuid.UUID], *, reached: bool = True) -> None:
    """Of a shop whose only owner goes: its name, its papers and its bills stay for the books. How to
    reach this person (`reached`: not while it still has open orders), where they were paid, and what
    the shop wrote about itself do not."""
    if not shops:
        return
    nobody: dict[str, Any] = {
        "account_name": GONE, "account_number_encrypted": b"", "account_last4": "",
    }  # fmt: skip
    _run(
        db,
        update(BuyerPaymentAccount)
        .where(BuyerPaymentAccount.seller_id.in_(shops))
        .values(**nobody),
        update(SellerPayoutAccount)
        .where(SellerPayoutAccount.seller_id.in_(shops))
        .values(**nobody),
        update(Store)
        .where(Store.seller_id.in_(shops))
        .values(description="", return_policy="", working_hours="", telegram_channel=None),
    )
    if reached:
        _run(
            db,
            update(Seller)
            .where(Seller.id.in_(shops))
            .values(contact_phone="", shop_address=GONE, shop_latitude=None, shop_longitude=None),
        )


def _forget_drafts(db: DbSession, shops: list[uuid.UUID], own: uuid.UUID) -> None:
    """The posts that were to become goods (D-210): those of a shop that is closed go with their photos.
    What a shop that goes on has brought is the shop's, and names this person no more."""
    of_them = BroughtPost.seller_id.in_(shops)
    photos = select(BroughtPhoto.file_key, BroughtPhoto.small_key).join(
        BroughtPost, BroughtPost.id == BroughtPhoto.post_id
    )
    keys = [key for row in db.execute(photos.where(of_them)) for key in row if key]
    for start in range(0, len(keys), 100):
        notifications.enqueue(db, TOPIC_FILES, {"keys": keys[start : start + 100]})
    _run(
        db,
        delete(BroughtPost).where(of_them),
        delete(BroughtChannel).where(BroughtChannel.seller_id.in_(shops)),
        delete(BroughtTerms).where(BroughtTerms.seller_id.in_(shops)),
        delete(BroughtFor).where(BroughtFor.user_id == own),
        update(BroughtPost).where(BroughtPost.user_id == own).values(user_id=None),
        update(BroughtTerms).where(BroughtTerms.own_by == own).values(own_by=None),
    )


def _closed_since(db: DbSession) -> list[uuid.UUID]:
    """Shops that staff closed after their only owner was gone: now nobody has to be reached there."""
    owner, person = aliased(SellerMember), aliased(User)
    owned_by = exists().where(
        owner.seller_id == Seller.id,
        owner.role == SellerRole.OWNER.value,
        person.id == owner.user_id,
    )
    return list(
        db.scalars(
            select(Seller.id).where(
                Seller.status == SellerStatus.CLOSED.value,
                Seller.contact_phone != "",
                owned_by.where(person.status == UserStatus.DELETED.value),
                ~owned_by.where(person.status != UserStatus.DELETED.value, owner.is_active),
            )
        )
    )


def _forget_person(db: DbSession, user: User, now: datetime) -> None:
    own = user.id
    alone = list(db.scalars(_alone_owned(own)))
    closed = [one for one in alone if db.get_one(Seller, one).status == SellerStatus.CLOSED.value]
    ever = select(SellerMember.seller_id).where(SellerMember.user_id == own)
    colleagues = select(SellerMember.user_id).where(SellerMember.seller_id.in_(ever))
    _leave_the_teams(db, user, now)
    called = [one for one in (user.name, user.phone) if one]
    told = Notification.params
    if called:
        # What their colleagues were told about them says it without the name.
        for key in ("who", "person"):
            _run(
                db,
                update(Notification)
                .where(
                    or_(
                        Notification.user_id.in_(colleagues),
                        Notification.user_id.in_(select(StaffMember.user_id)),
                    ),
                    told[key].astext.in_(called),
                )
                .values(params=told.op("||")(func.jsonb_build_object(key, None))),
            )
    if user.phone is not None:
        _run(
            db,
            delete(NumberProof).where(NumberProof.phone == user.phone),
            delete(OtpChallenge).where(OtpChallenge.phone == user.phone),
            delete(OtpLock).where(OtpLock.phone == user.phone),
            delete(SellerInvitation).where(SellerInvitation.phone == user.phone),
            delete(SmsMessage).where(SmsMessage.phone_ref == phone_reference(user.phone)),
        )
    if user.bound_telegram_id is not None:
        _run(
            db,
            delete(BroughtMessage).where(BroughtMessage.telegram_id == user.bound_telegram_id),
            delete(TelegramAppVisit).where(TelegramAppVisit.telegram_id == user.bound_telegram_id),
            delete(TelegramSignIn).where(TelegramSignIn.telegram_id == user.bound_telegram_id),
            delete(TelegramLinkToken).where(
                TelegramLinkToken.telegram_id == user.bound_telegram_id
            ),
        )
    _forget_drafts(db, closed, own)
    _forget_shops(db, closed)
    # Only after an older backup: one that was stopped because it has open orders there.
    _forget_shops(db, [one for one in alone if one not in closed], reached=False)
    from markx.saying_no import service as saying_no  # it reads orders, which read accounts

    saying_no.forget_a_writer(db, own)
    _run(
        db,
        update(ProductQuestion)
        .where(ProductQuestion.asker_user_id == own)
        .values(asker_user_id=None),
        # What they had hidden, who had hidden them, and the shops that took no orders from them (D-216).
        delete(HiddenShop).where(HiddenShop.user_id == own),
        delete(HiddenWriter).where(
            or_(HiddenWriter.user_id == own, HiddenWriter.writer_user_id == own)
        ),
        delete(BuyerRefusal).where(
            or_(
                BuyerRefusal.user_id == own,
                *([BuyerRefusal.phone_hash == number_ref(user.phone)] if user.phone else []),
            )
        ),
        update(Report).where(Report.reporter_user_id == own).values(reporter_user_id=None),
        update(ProductRequest)
        .where(ProductRequest.user_id == own)
        .values(user_id=None, contact_phone=None, note=None, asker_hash=None),
        update(AnalyticsEvent)
        .where(AnalyticsEvent.user_id == own)
        .values(user_id=None, anon_id=None),
        delete(SearchQuery).where(SearchQuery.user_id == own),
        delete(Cart).where(Cart.user_id == own),
        delete(DataRequest).where(DataRequest.user_id == own),
        delete(Notification).where(Notification.user_id == own),
        delete(StaffNoticeEvent).where(StaffNoticeEvent.user_id == own),
        delete(StaffNotice).where(StaffNotice.user_id == own),
        delete(EmailLink).where(EmailLink.user_id == own),
        delete(EmailRecord).where(EmailRecord.user_id == own),
        delete(AccountInvitation).where(AccountInvitation.user_id == own),
        delete(AccountRecoveryCode).where(AccountRecoveryCode.user_id == own),
        delete(TelegramSignIn).where(TelegramSignIn.user_id == own),
        delete(GoogleSignIn).where(
            # Only what is this person's: an empty word would mean everybody who is signing in now.
            or_(GoogleSignIn.user_id == own, *(
                column == word
                for column, word in (
                    (GoogleSignIn.google_sub, user.google_sub), (GoogleSignIn.email, user.email),
                )
                if word is not None
            ))
        ),
        delete(TelegramLinkToken).where(TelegramLinkToken.user_id == own),
        delete(Phone).where(Phone.user_id == own),
        delete(KnownBrowser).where(KnownBrowser.user_id == own),
        delete(Session).where(Session.user_id == own),
        # A Telegram account that was being taken off, or was: whose it was is told by nothing now.
        update(TelegramRemoval)
        .where(TelegramRemoval.user_id == own)
        .values(
            telegram_id=None, phone_hash=None, telegram_hash=None, token_hash=None,
            status=case(
                (TelegramRemoval.ended_at.is_(None), RemovalStatus.REFUSED.value),
                else_=TelegramRemoval.status,
            ),
            ended_at=func.coalesce(TelegramRemoval.ended_at, now),
        ),
        # Somebody who was staff once: the row stays, for what it signed; its keys open nothing.
        update(StaffMember)
        .where(StaffMember.user_id == own)
        .values(password_hash="!", totp_secret_encrypted=None),  # noqa: S106 (no password at all)
        update(User)
        .where(User.id == own)
        .values(
            status=UserStatus.DELETED.value, name=None, phone=None, email=None,
            email_confirmed_at=None, new_email=None, new_email_asked_at=None, password_hash=None,
            password_changed_at=None, telegram_id=None, telegram_linked_at=None,
            bound_telegram_id=None, telegram_unlinked_at=None, telegram_refused_at=None,
            google_sub=None, google_email=None, google_linked_at=None,
            email_hint_closed_at=None, buyer_reliability=None, last_seen_at=None,
        ),
    )  # fmt: skip
