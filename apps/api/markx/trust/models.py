from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from markx.core.db import Base, CreatedAt, Timestamps, UUIDPrimaryKey, in_check


class ReportTarget(StrEnum):
    PRODUCT = "product"
    OFFER = "offer"
    STORE = "store"
    REVIEW = "review"
    QUESTION = "question"
    # A person, by what MarkX knows them from (D-216): the shop's part of an order, a review, a question.
    BUYER = "buyer"
    REVIEW_WRITER = "review_writer"
    QUESTION_WRITER = "question_writer"


class ProblemType(StrEnum):
    NOT_RECEIVED = "not_received"
    WRONG_ITEM = "wrong_item"
    NOT_AS_DESCRIBED = "not_as_described"
    DAMAGED = "damaged"
    SUSPECTED_FAKE = "suspected_fake"
    OTHER = "other"
    # Since D-176.
    DOES_NOT_FIT = "does_not_fit"
    FILE_DOES_NOT_OPEN = "file_does_not_open"
    KEY_DOES_NOT_WORK = "key_does_not_work"


class CaseStatus(StrEnum):
    OPEN = "open"
    SELLER_RESPONDED = "seller_responded"
    RESOLVED = "resolved"


class CaseDecision(StrEnum):
    NO_ACTION = "no_action"
    SELLER_REFUNDED = "seller_refunded"
    PART_BACK = "part_back"
    ANOTHER_PIECE = "another_piece"


class CaseStage(StrEnum):
    """Where a problem stands (D-176), and so who has to act: the shop answers, the buyer says yes or
    no, the shop does what was agreed, the buyer says whether it is there, or staff decide."""

    SHOP = "shop"
    BUYER = "buyer"
    DOING = "doing"
    CHECK = "check"
    STAFF = "staff"
    DONE = "done"


class Way(StrEnum):
    """How a problem can end. `none`: the shop does not agree."""

    ANOTHER_PIECE = "another_piece"
    PART_BACK = "part_back"
    ALL_BACK = "all_back"
    NONE = "none"


class StaffWhy(StrEnum):
    """Why staff decide."""

    KIND = "kind"  # it may be a fake, or it never came; or it was reported before D-176
    NO_ANSWER = "no_answer"
    DISAGREES = "disagrees"
    BUYER_NO = "buyer_no"
    BUYER_SILENT = "buyer_silent"
    NOT_DONE = "not_done"
    BUYER_SAYS_NOT = "buyer_says_not"


WISHES = (Way.ANOTHER_PIECE.value, Way.PART_BACK.value, Way.ALL_BACK.value, "unknown")


class ReviewStatus(StrEnum):
    """Only `published` reviews are shown and counted (D-066)."""

    PUBLISHED = "published"
    # Waiting for staff: a pattern check flagged it (contact details in the
    # text, many reviews of one seller by one buyer).
    HELD = "held"
    HIDDEN = "hidden"


class Review(UUIDPrimaryKey, Timestamps, Base):
    """A rating that only a real completed order can create (blueprint D.15,
    C-18; D-066). The buyer rates the product and the seller; the seller may
    reply once (S-16); staff moderate (AD-12). A seller cannot remove one."""

    __tablename__ = "reviews"
    __table_args__ = (
        in_check("moderation_status", ReviewStatus),
        CheckConstraint("product_rating between 1 and 5", name="product_rating_range"),
        CheckConstraint("seller_rating between 1 and 5", name="seller_rating_range"),
        CheckConstraint(
            "(seller_reply is null) = (seller_replied_at is null)", name="reply_fields_together"
        ),
        CheckConstraint("length(body) <= 2000", name="body_length"),
        CheckConstraint(
            "seller_reply is null or length(btrim(seller_reply)) between 1 and 1000",
            name="reply_length",
        ),
        CheckConstraint(
            "moderation_status <> 'held' or held_reason is not null", name="held_has_reason"
        ),
        CheckConstraint(
            "moderation_status <> 'hidden' or moderation_reason is not null",
            name="hidden_has_reason",
        ),
        Index("ix_reviews_product_id", "product_id"),
        Index("ix_reviews_seller_id", "seller_id"),
        Index("ix_reviews_status_created", "moderation_status", "created_at"),
        Index("ix_reviews_buyer_created", "buyer_user_id", "created_at"),
    )

    # One review per order item (G.8 rule 2).
    order_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("order_items.id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
    )
    buyer_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT"), nullable=False
    )
    product_rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    seller_rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    moderation_status: Mapped[str] = mapped_column(Text, nullable=False, server_default="published")
    held_reason: Mapped[str | None] = mapped_column(Text)
    moderation_reason: Mapped[str | None] = mapped_column(Text)
    moderated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    moderated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    seller_reply: Mapped[str | None] = mapped_column(Text)
    seller_replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RatingSummary(Base):
    """Rating totals for one product or one seller, from its published reviews
    (D.15: "rating totals are updated in the background"; D-066). Derived:
    the worker rebuilds a row from the reviews whenever one changes, and a
    daily job rebuilds them all."""

    __tablename__ = "rating_summaries"
    __table_args__ = (
        in_check("subject_type", ("product", "seller")),
        CheckConstraint("review_count >= 0", name="review_count_non_negative"),
        CheckConstraint(
            "rating_sum between review_count and 5 * review_count", name="rating_sum_range"
        ),
        CheckConstraint(
            "count_1 >= 0 and count_2 >= 0 and count_3 >= 0 and count_4 >= 0 and count_5 >= 0",
            name="counts_non_negative",
        ),
        CheckConstraint(
            "count_1 + count_2 + count_3 + count_4 + count_5 = review_count",
            name="counts_add_up",
        ),
    )

    subject_type: Mapped[str] = mapped_column(Text, primary_key=True)
    subject_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    review_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    rating_sum: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    count_1: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    count_2: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    count_3: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    count_4: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    count_5: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ReportReason(StrEnum):
    """Why someone flags a listing, store or review (C-30; D-067)."""

    COUNTERFEIT = "counterfeit"
    PROHIBITED = "prohibited"
    WRONG_INFORMATION = "wrong_information"
    OFFENSIVE = "offensive"
    FRAUD = "fraud"
    SPAM = "spam"
    OTHER = "other"


class ReportStatus(StrEnum):
    OPEN = "open"
    ACTIONED = "actioned"
    DISMISSED = "dismissed"


class Report(UUIDPrimaryKey, CreatedAt, Base):
    """A flag on a product, an offer, a store or a review, feeding the staff
    queue (C-30, AD-16; D-067). Staff resolve it as actioned or dismissed
    with a written note; nothing is deleted."""

    __tablename__ = "reports"
    __table_args__ = (
        in_check("target_type", ReportTarget),
        in_check("status", ReportStatus),
        in_check("reason", ReportReason, name="reason_allowed"),
        CheckConstraint("length(btrim(reason)) > 0", name="reason_present"),
        CheckConstraint("note is null or length(note) <= 500", name="note_length"),
        CheckConstraint("(status = 'open') = (resolved_at is null)", name="resolved_when_closed"),
        CheckConstraint(
            "status = 'open' or length(btrim(resolution_note)) > 0", name="resolution_has_note"
        ),
        Index("ix_reports_status_created", "status", "created_at"),
        Index("ix_reports_target", "target_type", "target_id", "status"),
        # One open report per person and target: a second tap is not a second voice.
        Index(
            "uq_reports_open_per_reporter",
            "target_type",
            "target_id",
            "reporter_user_id",
            unique=True,
            postgresql_where=text("status = 'open' and reporter_user_id is not null"),
        ),
    )

    target_type: Mapped[str] = mapped_column(Text, nullable=False)
    target_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    reporter_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="open")
    resolution_note: Mapped[str | None] = mapped_column(Text)
    resolved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DisputeCase(UUIDPrimaryKey, Timestamps, Base):
    """A problem a buyer raised on a delivered order (blueprint D.17). Shop and buyer settle it
    themselves, or staff decide (D-176).

    In Release 1 MarkX records the outcome and moves no money.
    """

    __tablename__ = "dispute_cases"
    __table_args__ = (
        in_check("problem_type", ProblemType),
        in_check("status", CaseStatus),
        in_check("decision", CaseDecision),
        CheckConstraint(
            "(status = 'resolved') = (decision is not null)", name="resolved_has_decision"
        ),
        # A written reason on every decision (blueprint I.5).
        CheckConstraint(
            "decision is null or length(btrim(decision_reason)) > 0", name="decision_has_reason"
        ),
        Index("ix_dispute_cases_status_due", "status", "decision_due_at"),
        in_check("stage", CaseStage),
        in_check("wish", WISHES),
        in_check("way", Way),
        in_check("shop_way", Way),
        in_check("staff_why", StaffWhy),
        in_check("settled_by", ("both", "staff")),
        in_check("done_by", ("buyer", "time", "staff")),
        CheckConstraint("(stage = 'done') = (status = 'resolved')", name="done_is_resolved"),
        CheckConstraint(
            "(way is not distinct from 'part_back') = (amount_santim is not null)",
            name="part_has_an_amount",
        ),
        CheckConstraint("amount_santim > 0", name="amount_positive"),
        CheckConstraint("not goods_back or way = 'all_back'", name="goods_back_with_the_money"),
        CheckConstraint("(settled_by is null) = (settled_at is null)", name="settled_together"),
        CheckConstraint("settled_by is null or way <> 'none'", name="settled_on_a_way"),
        CheckConstraint(
            "stage not in ('doing', 'check') or settled_by is not null", name="doing_was_settled"
        ),
        CheckConstraint(
            "stage <> 'staff' or (staff_why is not null and staff_since is not null)",
            name="staff_know_why",
        ),
        Index("ix_dispute_cases_stage", "stage", "answer_due_at"),
    )

    seller_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("seller_orders.id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
    )
    # Null: a guest, by the order's own link (D-176).
    opened_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    problem_type: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="open")
    decision: Mapped[str | None] = mapped_column(Text)
    decision_reason: Mapped[str | None] = mapped_column(Text)
    decision_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stage: Mapped[str] = mapped_column(Text, nullable=False, server_default="shop")
    wish: Mapped[str] = mapped_column(Text, nullable=False, server_default="unknown")
    # The shop's answer: until when it is due, when it was reminded, and what it offers. Each offer has
    # a number, so that the buyer says yes to the one that they have read.
    answer_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    offer_number: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    way: Mapped[str | None] = mapped_column(Text)
    amount_santim: Mapped[int | None] = mapped_column(BigInteger)
    goods_back: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    way_reason: Mapped[str | None] = mapped_column(Text)
    offered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The buyer was asked a second time: of the offer, or whether it is there.
    asked_again_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Agreed by both, or decided by staff: what the shop has to do, until when, and whether it is there.
    settled_by: Mapped[str | None] = mapped_column(Text)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    do_by: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    said_done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    done_by: Mapped[str | None] = mapped_column(Text)
    staff_why: Mapped[str | None] = mapped_column(Text)
    staff_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Goods that came back: the shop has looked at them, and says which are good to sell.
    goods_good_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # What the shop had answered, once staff decided something else.
    shop_way: Mapped[str | None] = mapped_column(Text)
    shop_amount_santim: Mapped[int | None] = mapped_column(BigInteger)
    shop_goods_back: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    shop_reason: Mapped[str | None] = mapped_column(Text)


class DisputeItem(Base):
    """One line of the order that is wrong, and how many of it (D-176)."""

    __tablename__ = "dispute_items"
    __table_args__ = (CheckConstraint("quantity > 0", name="quantity_positive"),)

    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("dispute_cases.id", ondelete="RESTRICT"), primary_key=True
    )
    order_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("order_items.id", ondelete="RESTRICT"), primary_key=True
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    # The other size in its place (D-209), where shop and buyer settle on one; else the same goods.
    other_offer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("offers.id", ondelete="RESTRICT")
    )
    # What that size was called when they settled on it: {"ways": [...], "words": [...]}.
    other_choice: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))


class DisputeReplacedItem(UUIDPrimaryKey, CreatedAt, Base):
    """A key or a file that did not work and gave way to another one (D-176): each of them is kept."""

    __tablename__ = "dispute_replaced_items"
    __table_args__ = (
        CheckConstraint("num_nonnulls(key_encrypted, asset_id) = 1", name="a_key_or_a_file"),
        Index("ix_dispute_replaced_items_line", "case_id", "order_item_id"),
    )

    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("dispute_cases.id", ondelete="RESTRICT"), nullable=False
    )
    order_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("order_items.id", ondelete="RESTRICT"), nullable=False
    )
    key_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)
    asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("digital_assets.id", ondelete="RESTRICT")
    )


class DisputeMessage(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "dispute_messages"
    __table_args__ = (
        in_check("author_type", ("buyer", "seller", "staff")),
        CheckConstraint("length(btrim(body)) > 0", name="body_present"),
        Index("ix_dispute_messages_case_created", "case_id", "created_at"),
        # The same message sent twice arrives once (D-128), as an order does
        # (D.10). Scoped to its author on one case.
        Index(
            "uq_dispute_messages_case_author_key",
            "case_id",
            "author_user_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key is not null"),
        ),
        CheckConstraint(
            "author_user_id is not null or author_type = 'buyer'",
            name="only_a_guest_has_no_account",
        ),
        Index(
            "uq_dispute_messages_case_guest_key", "case_id", "idempotency_key", unique=True,
            postgresql_where=text("idempotency_key is not null and author_user_id is null"),
        ),
    )  # fmt: skip

    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("dispute_cases.id", ondelete="RESTRICT"), nullable=False
    )
    author_type: Mapped[str] = mapped_column(Text, nullable=False)
    # Null: a guest (D-176).
    author_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    # Empty: written before D-128, or sent by a page that was open then.
    idempotency_key: Mapped[str | None] = mapped_column(Text)


class ProblemPhoto(UUIDPrimaryKey, CreatedAt, Base):
    """A photo added to a reported problem as evidence (blueprint C-16, D.17,
    I.5; D-062). Private: re-encoded to WebP without metadata, kept in
    private storage and opened only through a short-lived link issued to the
    buyer, a member of the seller who handles orders, or staff."""

    __tablename__ = "problem_photos"
    __table_args__ = (
        in_check("author_type", ("buyer", "seller")),
        CheckConstraint("width > 0 and height > 0", name="dimensions_positive"),
        CheckConstraint("size_bytes > 0", name="size_positive"),
        Index("ix_problem_photos_case_created", "case_id", "created_at"),
        # As for messages: a photo sent twice takes one place, not two (D-128).
        Index(
            "uq_problem_photos_case_sender_key",
            "case_id",
            "uploaded_by_user_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key is not null"),
        ),
        CheckConstraint(
            "uploaded_by_user_id is not null or author_type = 'buyer'",
            name="only_a_guest_has_no_account",
        ),
        Index(
            "uq_problem_photos_case_guest_key", "case_id", "idempotency_key", unique=True,
            postgresql_where=text("idempotency_key is not null and uploaded_by_user_id is null"),
        ),
    )  # fmt: skip

    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("dispute_cases.id", ondelete="RESTRICT"), nullable=False
    )
    author_type: Mapped[str] = mapped_column(Text, nullable=False)
    # Null: a guest (D-176).
    uploaded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    file_key: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(Text)
