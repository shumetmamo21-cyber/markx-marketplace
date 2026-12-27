"""Questions to a shop before buying (D-172)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Text, false, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from markx.core.db import Base, CreatedAt, UUIDPrimaryKey

MAX_QUESTION = 300
MAX_ANSWER = 600


class ProductQuestion(UUIDPrimaryKey, CreatedAt, Base):
    """One question about one product to one shop that sells it, and the shop's answer. Who asked
    is known to MarkX only, and is forgotten after 90 days (`service.forget_askers`)."""

    __tablename__ = "product_questions"
    __table_args__ = (
        CheckConstraint(
            f"char_length(btrim(body)) between 1 and {MAX_QUESTION}", name="body_length"
        ),
        CheckConstraint(
            f"answer is null or char_length(btrim(answer)) between 1 and {MAX_ANSWER}",
            name="answer_length",
        ),
        CheckConstraint("(answer is null) = (answered_at is null)", name="answered_when_said"),
        CheckConstraint(
            "taken_down_at is null or char_length(btrim(taken_down_reason)) > 0",
            name="taken_down_with_reason",
        ),
        Index("ix_product_questions_product", "product_id", "answered_at"),
        Index("ix_product_questions_seller", "seller_id", "created_at"),
        Index("ix_product_questions_asker", "asker_user_id", "created_at"),
        # Sent again after an answer that was lost on the way, it is still one question.
        Index(
            "uq_product_questions_asker_key", "asker_user_id", "idempotency_key", unique=True,
            postgresql_where=text("asker_user_id is not null"),
        ),
        # One question at a time to one shop about one product.
        Index(
            "uq_product_questions_waiting", "asker_user_id", "product_id", "seller_id",
            unique=True,
            postgresql_where=text(
                "asker_user_id is not null and answer is null and taken_down_at is null"
            ),
        ),
    )  # fmt: skip

    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT"), nullable=False
    )
    asker_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    # Its answer is for whoever asked, and stands on no page for others.
    only_for_me: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[str | None] = mapped_column(Text)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    answered_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    # Its buyer was told, once, that the shop has not answered yet.
    wait_told_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    taken_down_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    taken_down_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    taken_down_reason: Mapped[str | None] = mapped_column(Text)
