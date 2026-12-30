"""A shop's monthly bill for MarkX's fee (D-116; the founder's request of
3 December 2026, part 4).

MarkX never holds a buyer's money: a buyer pays the shop directly. The fee on
each completed sale (`fee_charges`, D-045) is what the shop owes MarkX, and
once a month MarkX prepares one bill per shop: its completed sales, their
fees, any fee reversed since, and the total. A bill starts as a draft; staff
review it and send it; the shop pays MarkX by telebirr or bank transfer, and
staff record that payment. A sent bill never changes: a fee reversed later is
credited on the shop's next bill.

Since D-175 a bill has a number that the shop writes beside its payment, the
shop says that it has paid (`BillClaim`), and a bill can be paid in parts, too
much or twice (`BillPayment`): what is too much comes off a later bill
(`BillCarried`). Since D-189 staff can give more time for one bill (`BillMoreTime`).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from markx.core.db import Base, CreatedAt, UUIDPrimaryKey, in_check


class BillStatus(StrEnum):
    DRAFT = "draft"
    SENT = "sent"
    PAID = "paid"


class BillLineKind(StrEnum):
    # A completed sale and the fee charged on it.
    FEE = "fee"
    # A fee taken back: the sale was refunded or returned after it completed.
    REVERSAL = "reversal"
    # An earlier bill that came to less than zero, taken off this one.
    CREDIT = "credit"


class BillPaymentMethod(StrEnum):
    """How a shop paid MarkX: the founder's two ways (PROVISIONAL P-116-6)."""

    TELEBIRR = "telebirr"
    BANK_TRANSFER = "bank_transfer"


class ClaimAnswer(StrEnum):
    """What staff found of a payment that a shop had said (D-175)."""

    ALL = "all"
    PART = "part"
    NOTHING = "nothing"


class SellerBill(UUIDPrimaryKey, CreatedAt, Base):
    """One shop's bill for one calendar month (Addis Ababa time)."""

    __tablename__ = "seller_bills"
    __table_args__ = (
        UniqueConstraint("seller_id", "month"),
        in_check("status", BillStatus),
        in_check("paid_method", BillPaymentMethod),
        CheckConstraint("extract(day from month) = 1", name="month_is_first_day"),
        CheckConstraint(
            "sales_santim >= 0 and fees_santim >= 0 and reversals_santim >= 0 "
            "and credit_santim >= 0",
            name="parts_non_negative",
        ),
        CheckConstraint(
            "total_santim = fees_santim - reversals_santim - credit_santim", name="total_adds_up"
        ),
        CheckConstraint(
            "(status = 'draft') = (sent_at is null) and (sent_at is null) = (due_at is null)",
            name="sent_has_time_and_due_day",
        ),
        CheckConstraint(
            "(status = 'paid') = (paid_at is not null and paid_method is not null)",
            name="paid_has_time_and_method",
        ),
        CheckConstraint("status <> 'paid' or total_santim > 0", name="paid_only_when_owed"),
        CheckConstraint(
            "paused_at is null or (sent_at is not null and total_santim > 0)",
            name="paused_only_when_owed",
        ),
        UniqueConstraint("number"),
        CheckConstraint("number ~ '^[1-9][0-9]{5,11}$'", name="number_is_digits"),
        CheckConstraint(
            "came_santim >= 0 and came_santim <= greatest(total_santim, 0)",
            name="came_at_most_all",
        ),
        CheckConstraint(
            "(status = 'paid') = (total_santim > 0 and came_santim = total_santim)",
            name="paid_when_all_came",
        ),
        CheckConstraint("status <> 'draft' or came_santim = 0", name="nothing_comes_of_a_draft"),
        Index("ix_seller_bills_status_due", "status", "due_at"),
    )

    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT"), nullable=False
    )
    # What the shop writes beside its payment (D-175). The database makes it; it never changes.
    number: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("markx_bill_number()")
    )
    # The first day of the month the bill covers.
    month: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="draft")
    # The value of the completed sales on the bill, and their fees.
    sales_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    fees_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # Fees taken back, and an earlier bill's credit; both shown as positive.
    reversals_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    credit_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # What the shop owes MarkX; below zero, MarkX owes the shop, taken off its next bill.
    total_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # What has come of it: of payments for it, and of what was too much before.
    came_santim: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Until when the rest is to be paid: set by the first part that came, and by no later one
    # (D-189); and before when the bill pauses nothing.
    rest_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    no_pause_before: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Until when staff have given the shop more time (`BillMoreTime`): 8:00 on the last day.
    more_time_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # An answer of staff said that it is due: no reminder comes beside it.
    told_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When this bill, unpaid, paused the shop's new orders; empty again once that pause was lifted
    # although the bill is not paid yet.
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_method: Mapped[str | None] = mapped_column(Text)
    paid_reference: Mapped[str | None] = mapped_column(Text)
    paid_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    payment_ledger_transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ledger_transactions.id", ondelete="RESTRICT")
    )

    @property
    def left_santim(self) -> int:
        """What is still to be paid; nothing when MarkX owes the shop."""
        return max(self.total_santim, 0) - self.came_santim

    @property
    def pay_by(self) -> datetime | None:
        """Until when: the due day, or later for the rest once a part came, or because staff have
        given more time."""
        days = [day for day in (self.rest_due_at or self.due_at, self.more_time_at) if day]
        return max(days, default=None)


class SellerBillLine(UUIDPrimaryKey, CreatedAt, Base):
    """One line of a bill. A fee is billed once, and its reversal once."""

    __tablename__ = "seller_bill_lines"
    __table_args__ = (
        in_check("kind", BillLineKind),
        CheckConstraint(
            "(kind = 'credit') = (fee_charge_id is null and seller_order_id is null "
            "and from_bill_id is not null)",
            name="credit_names_its_bill",
        ),
        CheckConstraint("kind <> 'fee' or amount_santim >= 0", name="fee_not_negative"),
        CheckConstraint("kind = 'fee' or amount_santim < 0", name="reversal_and_credit_negative"),
        CheckConstraint("item_value_santim >= 0", name="item_value_non_negative"),
        Index(
            "uq_seller_bill_lines_once",
            "fee_charge_id",
            "kind",
            unique=True,
            postgresql_where=text("fee_charge_id is not null"),
        ),
        Index(
            "uq_seller_bill_lines_credit_once",
            "from_bill_id",
            unique=True,
            postgresql_where=text("kind = 'credit'"),
        ),
        Index("ix_seller_bill_lines_bill_id", "bill_id"),
    )

    bill_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("seller_bills.id", ondelete="RESTRICT"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    fee_charge_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("fee_charges.id", ondelete="RESTRICT")
    )
    seller_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("seller_orders.id", ondelete="RESTRICT")
    )
    from_bill_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("seller_bills.id", ondelete="RESTRICT")
    )
    # When it happened: the sale's completion, the reversal, or the end of
    # the earlier bill's month.
    happened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    item_value_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    amount_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)


class BillClaim(UUIDPrimaryKey, CreatedAt, Base):
    """ "I have paid", as the shop says it, and what staff answered (D-175). It is the shop's word:
    nothing is paid by it. A correction is a new line, and the one before says when."""

    __tablename__ = "seller_bill_claims"
    __table_args__ = (
        in_check("method", BillPaymentMethod),
        in_check("answer", ClaimAnswer),
        CheckConstraint("amount_santim > 0", name="amount_above_zero"),
        CheckConstraint("(answer is null) = (answered_at is null)", name="answer_has_time"),
        CheckConstraint("replaced_at is null or answer is null", name="corrected_or_answered"),
        CheckConstraint(
            "answer is distinct from 'nothing' or length(btrim(answer_words)) > 0",
            name="nothing_has_words",
        ),
        Index("ix_seller_bill_claims_bill_id", "bill_id", "created_at"),
        Index(
            "uq_seller_bill_claims_one_waits",
            "bill_id",
            unique=True,
            postgresql_where=text("answered_at is null and replaced_at is null"),
        ),
    )

    bill_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("seller_bills.id", ondelete="RESTRICT"), nullable=False
    )
    said_by_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    paid_on: Mapped[date] = mapped_column(Date, nullable=False)
    method: Mapped[str] = mapped_column(Text, nullable=False)
    amount_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reference: Mapped[str] = mapped_column(Text, nullable=False)
    # When the shop corrected it, before staff had looked.
    replaced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    answer: Mapped[str | None] = mapped_column(Text)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    answered_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # A word to the shop: always when nothing came.
    answer_words: Mapped[str | None] = mapped_column(Text)


class BillPayment(UUIDPrimaryKey, CreatedAt, Base):
    """Money of a shop that came to MarkX's own account, written down by staff for a bill. Never
    changed or deleted; each is in the ledger with its whole amount."""

    __tablename__ = "seller_bill_payments"
    __table_args__ = (
        in_check("method", BillPaymentMethod),
        CheckConstraint("amount_santim > 0", name="amount_above_zero"),
        CheckConstraint(
            "for_bill_santim >= 0 and for_bill_santim <= amount_santim",
            name="for_bill_at_most_all",
        ),
        UniqueConstraint("claim_id"),
        UniqueConstraint("ledger_transaction_id"),
        Index("ix_seller_bill_payments_bill_id", "bill_id"),
    )

    bill_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("seller_bills.id", ondelete="RESTRICT"), nullable=False
    )
    # Empty: the shop had not said it.
    claim_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("seller_bill_claims.id", ondelete="RESTRICT")
    )
    method: Mapped[str] = mapped_column(Text, nullable=False)
    reference: Mapped[str | None] = mapped_column(Text)
    paid_on: Mapped[date | None] = mapped_column(Date)
    amount_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # How much of it this bill needed; the rest was too much and comes off a later one.
    for_bill_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    recorded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    ledger_transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ledger_transactions.id", ondelete="RESTRICT"),
        nullable=False,
    )


class BillCarried(UUIDPrimaryKey, CreatedAt, Base):
    """What was too much of a payment, and off which later bill it came."""

    __tablename__ = "seller_bill_carried"
    __table_args__ = (
        CheckConstraint("amount_santim > 0", name="amount_above_zero"),
        UniqueConstraint("payment_id", "bill_id"),
        Index("ix_seller_bill_carried_bill_id", "bill_id"),
    )

    payment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("seller_bill_payments.id", ondelete="RESTRICT"),
        nullable=False,
    )
    bill_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("seller_bills.id", ondelete="RESTRICT"), nullable=False
    )
    amount_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)


class BillMoreTime(UUIDPrimaryKey, CreatedAt, Base):
    """More time that staff gave a shop for one bill (D-189): until which day, with a word that the
    shop reads. Never changed or deleted; the newest one counts."""

    __tablename__ = "seller_bill_more_time"
    __table_args__ = (
        CheckConstraint("length(btrim(words)) between 3 and 500", name="says_why"),
        Index("ix_seller_bill_more_time_bill_id", "bill_id"),
    )

    bill_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("seller_bills.id", ondelete="RESTRICT"), nullable=False
    )
    # The last day, in Addis Ababa.
    until: Mapped[date] = mapped_column(Date, nullable=False)
    words: Mapped[str] = mapped_column(Text, nullable=False)
    given_by_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
