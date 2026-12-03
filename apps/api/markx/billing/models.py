"""A shop's monthly bill for MarkX's fee (D-116; the founder's request of
3 December 2026, part 4).

MarkX never holds a buyer's money: a buyer pays the shop directly. The fee on
each completed sale (`fee_charges`, D-045) is what the shop owes MarkX, and
once a month MarkX prepares one bill per shop: its completed sales, their
fees, any fee reversed since, and the total. A bill starts as a draft; staff
review it and send it; the shop pays MarkX by telebirr or bank transfer, and
staff record that payment. A sent bill never changes: a fee reversed later is
credited on the shop's next bill.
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
        Index("ix_seller_bills_status_due", "status", "due_at"),
    )

    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT"), nullable=False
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
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When this bill, unpaid, paused the shop's new orders.
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_method: Mapped[str | None] = mapped_column(Text)
    paid_reference: Mapped[str | None] = mapped_column(Text)
    paid_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    payment_ledger_transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ledger_transactions.id", ondelete="RESTRICT")
    )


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
