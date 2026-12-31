"""Four texts, their published versions, and who accepted which (D-153).

The super administrator writes a draft and publishes it; a published version
never changes and is never removed: the next one gets the next number. The
database itself refuses to change either table but the drafts.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from markx.core.db import Base, CreatedAt, UUIDPrimaryKey, in_check


class RuleKind(StrEnum):
    BUYERS = "buyers"  # the terms for buyers
    SHOPS = "shops"  # the terms for shops
    PRIVACY = "privacy"  # the privacy notice
    RETURNS = "returns"


KINDS = tuple(kind.value for kind in RuleKind)


class AcceptedHow(StrEnum):
    REGISTERED = "registered"
    APPLIED = "applied"
    SELLER_CENTRE = "seller_centre"


class RuleDraft(Base):
    """The text being written: one for each kind, in both languages. Only staff read it."""

    __tablename__ = "rule_drafts"
    __table_args__ = (
        in_check("kind", KINDS),
        CheckConstraint("revision > 0", name="revision_positive"),
    )

    kind: Mapped[str] = mapped_column(Text, primary_key=True)
    body_en: Mapped[str] = mapped_column(Text, nullable=False)
    body_am: Mapped[str] = mapped_column(Text, nullable=False)
    # Grows with every change, so that two people never write over each other.
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_by_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # What this marketplace was called when it was written, in Latin letters (D-196); null: before that.
    written_as: Mapped[str | None] = mapped_column(Text)


class RuleText(UUIDPrimaryKey, CreatedAt, Base):
    """One published version. `created_at` is when it was published."""

    __tablename__ = "rule_texts"
    __table_args__ = (
        in_check("kind", KINDS),
        UniqueConstraint("kind", "version", name="uq_rule_texts_kind_version"),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint(
            "length(btrim(body_en)) > 0 and length(btrim(body_am)) > 0", name="both_languages"
        ),
    )

    kind: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    body_en: Mapped[str] = mapped_column(Text, nullable=False)
    body_am: Mapped[str] = mapped_column(Text, nullable=False)
    # From this day in Addis Ababa.
    holds_from: Mapped[date] = mapped_column(Date, nullable=False)
    published_by_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class RuleTelling(Base):
    """How far everybody with an account has been told of one published version (D-155):
    who has it stands in their own messages. No row: nobody yet."""

    __tablename__ = "rule_tellings"
    __table_args__ = (CheckConstraint("told >= 0", name="told_non_negative"),)

    rule_text_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("rule_texts.id", ondelete="RESTRICT"), primary_key=True
    )
    # The last account that was looked at: accounts have ids in the order they were made.
    up_to_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    told: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RuleAcceptance(UUIDPrimaryKey, CreatedAt, Base):
    """Which version somebody was shown and went on with, and when (`created_at`): a new
    account, or a shop through its owner."""

    __tablename__ = "rule_acceptances"
    __table_args__ = (
        in_check("how", tuple(how.value for how in AcceptedHow)),
        CheckConstraint("(how = 'registered') = (seller_id is null)", name="a_shop_or_a_person"),
        ForeignKeyConstraint(
            ["kind", "version"], ["rule_texts.kind", "rule_texts.version"],
            name="fk_rule_acceptances_kind_version_rule_texts", ondelete="RESTRICT",
        ),
        Index(
            "uq_rule_acceptances_shop", "seller_id", "kind", "version", unique=True,
            postgresql_where=text("seller_id is not null"),
        ),
        Index(
            "uq_rule_acceptances_person", "user_id", "kind", "version", unique=True,
            postgresql_where=text("seller_id is null"),
        ),
    )  # fmt: skip

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    seller_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT")
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    how: Mapped[str] = mapped_column(Text, nullable=False)
