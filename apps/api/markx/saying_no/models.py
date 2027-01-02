"""Whom somebody does not want to see, and from whom a shop takes no orders (D-216)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, LargeBinary, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from markx.core.db import Base, CreatedAt, UUIDPrimaryKey

HASH_BYTES = 32
_ONE_OWNER = "(user_id is null) <> (browser_hash is null)"
_HASH = f"browser_hash is null or octet_length(browser_hash) = {HASH_BYTES}"


class HiddenShop(UUIDPrimaryKey, CreatedAt, Base):
    """A shop that one person does not want to see: of an account, or of a browser without one."""

    __tablename__ = "hidden_shops"
    __table_args__ = (
        CheckConstraint(_ONE_OWNER, name="one_owner"),
        CheckConstraint(_HASH, name="browser_hash_length"),
        Index(
            "uq_hidden_shops_user", "user_id", "seller_id", unique=True,
            postgresql_where=text("user_id is not null"),
        ),
        Index(
            "uq_hidden_shops_browser", "browser_hash", "seller_id", unique=True,
            postgresql_where=text("browser_hash is not null"),
        ),
    )  # fmt: skip

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
    # A keyed hash of the cookie `browser`, never the cookie.
    browser_hash: Mapped[bytes | None] = mapped_column(LargeBinary)
    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="CASCADE"), nullable=False
    )


class HiddenWriter(UUIDPrimaryKey, CreatedAt, Base):
    """Somebody whose reviews and questions one person does not want to read. Nobody learns who it is: the
    list says only about which product they wrote. Once MarkX has forgotten who asked a question (D-172),
    that one question stands here instead, so that it does not come back."""

    __tablename__ = "hidden_writers"
    __table_args__ = (
        CheckConstraint(_ONE_OWNER, name="one_owner"),
        CheckConstraint(_HASH, name="browser_hash_length"),
        CheckConstraint("writer_user_id is null or question_id is null", name="writer_or_question"),
        Index(
            "uq_hidden_writers_user", "user_id", "writer_user_id", unique=True,
            postgresql_where=text("user_id is not null and writer_user_id is not null"),
        ),
        Index(
            "uq_hidden_writers_browser", "browser_hash", "writer_user_id", unique=True,
            postgresql_where=text("browser_hash is not null and writer_user_id is not null"),
        ),
        Index("ix_hidden_writers_user", "user_id"),
        Index("ix_hidden_writers_browser", "browser_hash"),
        Index("ix_hidden_writers_writer", "writer_user_id"),
    )  # fmt: skip

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
    browser_hash: Mapped[bytes | None] = mapped_column(LargeBinary)
    writer_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
    question_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("product_questions.id", ondelete="CASCADE")
    )
    # What stood under that product made this person hide the other.
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )


class BuyerRefusal(UUIDPrimaryKey, CreatedAt, Base):
    """A shop takes no orders and no questions from this buyer: from an account, and from the number with
    which somebody without one ordered. What is open goes on. It is ended, and never deleted, so that staff
    see a shop that shuts out many; with the buyer's account it goes."""

    __tablename__ = "buyer_refusals"
    __table_args__ = (
        CheckConstraint(
            f"phone_hash is null or octet_length(phone_hash) = {HASH_BYTES}",
            name="phone_hash_length",
        ),
        CheckConstraint("user_id is not null or phone_hash is not null", name="somebody"),
        CheckConstraint(
            "(seller_order_id is null) <> (question_id is null)", name="an_order_or_a_question"
        ),
        CheckConstraint("ended_at is not null or ended_by_user_id is null", name="ended_by_somebody"),
        Index(
            "uq_buyer_refusals_user", "seller_id", "user_id", unique=True,
            postgresql_where=text("ended_at is null and user_id is not null"),
        ),
        Index(
            "uq_buyer_refusals_phone", "seller_id", "phone_hash", unique=True,
            postgresql_where=text("ended_at is null and user_id is null"),
        ),
        Index("ix_buyer_refusals_user", "user_id"),
        Index("ix_buyer_refusals_phone_hash", "phone_hash"),
        Index("ix_buyer_refusals_seller", "seller_id", "created_at"),
    )  # fmt: skip

    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
    # A keyed hash of the number, never the number.
    phone_hash: Mapped[bytes | None] = mapped_column(LargeBinary)
    # How the shop knows them: by the order, or by the question.
    seller_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("seller_orders.id", ondelete="CASCADE")
    )
    question_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("product_questions.id", ondelete="CASCADE")
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
