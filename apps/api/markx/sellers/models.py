from __future__ import annotations

import uuid
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from markx.accounts.models import PHONE_PATTERN
from markx.core.db import Base, CreatedAt, Timestamps, UUIDPrimaryKey, in_check
from markx.delivery.models import IN_ADDIS_ABABA


class SellerKind(StrEnum):
    INDIVIDUAL = "individual"
    BUSINESS = "business"


class SellerStatus(StrEnum):
    APPLIED = "applied"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    CLOSED = "closed"


class ReviewState(StrEnum):
    # Being filled in by the applicant; staff do not see it yet.
    DRAFT = "draft"
    PENDING = "pending"
    NEEDS_DOCUMENTS = "needs_documents"
    APPROVED = "approved"
    REJECTED = "rejected"


class SellerRole(StrEnum):
    OWNER = "owner"
    MANAGER = "manager"
    CATALOGUE = "catalogue"
    ORDERS = "orders"
    FINANCE = "finance"


class SeenHow(StrEnum):
    """How MarkX saw the shop before it opened to buyers (D-180)."""

    VISIT = "visit"
    VIDEO_CALL = "video_call"


class SellerPlan(StrEnum):
    STARTER = "starter"
    PRO = "pro"
    BUSINESS = "business"


class DocumentType(StrEnum):
    OWNER_ID = "owner_id"
    BUSINESS_LICENCE = "business_licence"
    TIN_CERTIFICATE = "tin_certificate"
    SHOP_PHOTO = "shop_photo"
    OTHER = "other"


SLUG_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"


class Seller(UUIDPrimaryKey, Timestamps, Base):
    """A seller's legal identity (blueprint G.2). The public face is its store."""

    __tablename__ = "sellers"
    __table_args__ = (
        in_check("kind", SellerKind),
        in_check("status", SellerStatus),
        in_check("review_state", ReviewState),
        in_check("plan", SellerPlan),
        CheckConstraint("verification_level between 0 and 3", name="verification_level_range"),
        in_check("seen_how", SeenHow),
        CheckConstraint(
            "place_name is null or length(btrim(place_name)) between 1 and 80",
            name="place_name_length",
        ),
        CheckConstraint("away_by in ('shop', 'markx')", name="away_by_allowed"),
        CheckConstraint("(away_since is null) = (away_by is null)", name="away_since_and_by"),
        CheckConstraint(
            "case when away_by = 'shop' then back_on is not null else back_on is null end",
            name="away_until_a_day",
        ),
        # Empty once the only owner of a closed shop has deleted the own account (D-204).
        CheckConstraint(
            f"contact_phone ~ '{PHONE_PATTERN}' or (contact_phone = '' and status = 'closed')",
            name="contact_phone_format",
        ),
        # A business has a TIN; that is what makes it a business seller.
        CheckConstraint("kind <> 'business' or tin is not null", name="business_has_tin"),
        CheckConstraint(
            "(shop_latitude is null) = (shop_longitude is null)", name="shop_pin_complete"
        ),
        # Only an approved application trades or carries a verification level,
        # so no code path can activate a seller that staff did not approve.
        CheckConstraint(
            "status not in ('active', 'suspended') or review_state = 'approved'",
            name="trading_needs_approval",
        ),
        CheckConstraint(
            "verification_level = 0 or review_state = 'approved'", name="level_needs_approval"
        ),
        # One live seller per TIN. A closed or rejected seller frees the number.
        Index(
            "uq_sellers_tin_live",
            "tin",
            unique=True,
            postgresql_where=text("tin is not null and status <> 'closed'"),
        ),
        CheckConstraint(
            "confirmed_number_from_santim is null or confirmed_number_from_santim >= 0",
            name="confirmed_number_from_range",
        ),
        Index("ix_sellers_status_review_state", "status", "review_state"),
        Index("ix_sellers_town_id", "town_id"),
    )

    kind: Mapped[str] = mapped_column(Text, nullable=False)
    legal_name: Mapped[str] = mapped_column(Text, nullable=False)
    trade_name: Mapped[str] = mapped_column(Text, nullable=False)
    tin: Mapped[str | None] = mapped_column(Text)
    licence_number: Mapped[str | None] = mapped_column(Text)
    contact_phone: Mapped[str] = mapped_column(Text, nullable=False)
    # Where the shop stands (D-180). `place_name`: a town that is not on the list, as it was typed;
    # then the town is "another place" of its region.
    town_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("towns.id", ondelete="RESTRICT"), nullable=False,
        server_default=IN_ADDIS_ABABA,
    )  # fmt: skip
    place_name: Mapped[str | None] = mapped_column(Text)
    shop_address: Mapped[str] = mapped_column(Text, nullable=False)
    shop_latitude: Mapped[float | None] = mapped_column(Float)
    shop_longitude: Mapped[float | None] = mapped_column(Float)
    verification_level: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default="0"
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="applied")
    review_state: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When the applicant last sent the application to the staff queue.
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Level 2 needs a shop that MarkX has seen (blueprint C.6): staff write down when, and whether
    # they went there or saw it in a video call (D-180).
    shop_visited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    seen_how: Mapped[str | None] = mapped_column(Text)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Since when staff have the shop suspended (D-145); empty again once it is reinstated.
    # A shop that is closed while it is suspended keeps it, and its pictures stay out.
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Verification is re-checked every year (blueprint D.3).
    recheck_due_on: Mapped[date | None] = mapped_column(Date)
    plan: Mapped[str] = mapped_column(Text, nullable=False, server_default="starter")
    is_founding: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    # D-116: set while an unpaid monthly bill pauses the shop's new orders,
    # cleared as soon as staff record the payment. Orders already placed go on.
    bill_paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # From this sum on the shop takes only orders with a phone number that Telegram confirmed (D-216);
    # 0: every order. Empty, as every shop begins: it takes all.
    confirmed_number_from_santim: Mapped[int | None] = mapped_column(BigInteger)
    # "We are away" (D-171, `sellers/opening.py`): since when, on which day it is back, and who
    # said so. Without a day only when MarkX did, because orders passed without an answer. Empty
    # again once it is back; `returned_at` says when that was.
    away_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    back_on: Mapped[date | None] = mapped_column(Date)
    away_by: Mapped[str | None] = mapped_column(Text)
    returned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When staff let it sell again after a suspension (D-173): what waited meanwhile does not count.
    reinstated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # No order is taken before this moment: it is away, or closed for longer than an order may
    # wait. For lists and the search, which cannot work it out; the checkout asks the hours.
    orders_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SellerMember(UUIDPrimaryKey, CreatedAt, Base):
    """Who may act for a seller. A person can belong to several sellers."""

    __tablename__ = "seller_members"
    __table_args__ = (
        in_check("role", SellerRole),
        Index("uq_seller_members_seller_user", "seller_id", "user_id", unique=True),
        # Exactly one owner per seller (blueprint C.5): at most one by this index,
        # at least one because the owner is created with the seller.
        Index(
            "uq_seller_members_one_owner",
            "seller_id",
            unique=True,
            postgresql_where=text("role = 'owner' and is_active"),
        ),
        Index("ix_seller_members_user_id", "user_id"),
        CheckConstraint(
            "(removed_at is null) = (removed_by_user_id is null)", name="removed_by_and_when"
        ),
        CheckConstraint("removed_at is null or not is_active", name="removed_only_when_out"),
    )

    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    role: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    invited_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    # Who took this person out of the team, and when (D-127): a tap on the
    # wrong person is taken back by whoever made it, for a short while. Empty
    # for a seat that is in use, and for one switched off any other way.
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    removed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )


class SellerDocument(UUIDPrimaryKey, CreatedAt, Base):
    """An identity or licence document, held in private storage. Every view is logged."""

    __tablename__ = "seller_documents"
    __table_args__ = (
        in_check("doc_type", DocumentType),
        in_check("review_status", ("pending", "accepted", "rejected")),
        CheckConstraint("size_bytes > 0", name="size_positive"),
        Index("ix_seller_documents_seller_id", "seller_id"),
    )

    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT"), nullable=False
    )
    doc_type: Mapped[str] = mapped_column(Text, nullable=False)
    file_key: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    content_type: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    review_status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_on: Mapped[date | None] = mapped_column(Date)
    # Set when the shop sent another photo of the same paper before the application went out
    # (D-156). The row and its file stay; no page shows them.
    replaced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    uploaded_by_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class SellerInvitation(UUIDPrimaryKey, CreatedAt, Base):
    """Staff invite a phone number to apply (blueprint D.3: invite-only at launch).

    An invitation is used once, by the account that owns the phone number.
    """

    __tablename__ = "seller_invitations"
    __table_args__ = (
        CheckConstraint(f"phone ~ '{PHONE_PATTERN}'", name="phone_format"),
        CheckConstraint(
            "(used_at is null) = (used_by_seller_id is null)", name="used_fields_together"
        ),
        CheckConstraint("used_at is null or revoked_at is null", name="used_or_revoked_not_both"),
        # One open invitation per phone number.
        Index(
            "uq_seller_invitations_open_phone",
            "phone",
            unique=True,
            postgresql_where=text("used_at is null and revoked_at is null"),
        ),
    )

    phone: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    invited_by_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    used_by_seller_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT")
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SellerPayoutAccount(UUIDPrimaryKey, CreatedAt, Base):
    """Where a seller is paid. Collected in Release 1, used from Release 2 (S-13).

    The number is encrypted; only its last four digits are readable. A new
    account becomes effective only after a cooling-off period.
    """

    __tablename__ = "seller_payout_accounts"
    __table_args__ = (
        in_check("kind", ("bank", "wallet")),
        in_check("status", ("pending", "active", "replaced")),
        Index(
            "uq_seller_payout_accounts_one_active",
            "seller_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        Index(
            "uq_seller_payout_accounts_one_pending",
            "seller_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
    )

    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    provider_name: Mapped[str] = mapped_column(Text, nullable=False)
    account_name: Mapped[str] = mapped_column(Text, nullable=False)
    account_number_encrypted: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    account_last4: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class BuyerPaymentAccount(UUIDPrimaryKey, CreatedAt, Base):
    """Where the buyers of this shop's digital products pay it (D-132): a
    telebirr number or a bank account, and the name on it. Not the payout
    account above, which stays secret: this one is shown to the buyer of a
    digital order the shop has accepted.

    A row is never rewritten. A change writes a new row and marks the old one
    `replaced`, so an order keeps the very details its buyer was told
    (`orders.DigitalPayment`)."""

    __tablename__ = "seller_buyer_payment_accounts"
    __table_args__ = (
        in_check("kind", ("telebirr", "bank")),
        in_check("status", ("active", "replaced")),
        CheckConstraint("(kind = 'bank') = (bank_name is not null)", name="bank_has_its_name"),
        Index(
            "uq_seller_buyer_payment_accounts_one_active",
            "seller_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    bank_name: Mapped[str | None] = mapped_column(Text)
    account_name: Mapped[str] = mapped_column(Text, nullable=False)
    account_number_encrypted: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    account_last4: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class Store(UUIDPrimaryKey, Timestamps, Base):
    """The public shop front. One per seller at launch (blueprint D.4)."""

    __tablename__ = "stores"
    __table_args__ = (
        CheckConstraint(f"slug ~ '{SLUG_PATTERN}'", name="slug_format"),
        CheckConstraint("length(slug) between 3 and 60", name="slug_length"),
        CheckConstraint("length(btrim(name)) > 0", name="name_present"),
        CheckConstraint(
            "week_hours is null or (jsonb_typeof(week_hours) = 'array' "
            "and jsonb_array_length(week_hours) = 7)",
            name="week_of_seven_days",
        ),
    )

    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sellers.id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
    )
    slug: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    return_policy: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    working_hours: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    # From when to when it is open (D-171): seven days, Monday first, each {open, close} with a
    # {break_from, break_to} if it has one, or null when it is closed (`sellers/hours.py`). Null: it
    # has said nothing, and the hours of "Settings" count; its own words above stand on its page.
    week_hours: Mapped[list[dict[str, str] | None] | None] = mapped_column(JSONB(none_as_null=True))
    # When the shop said them itself; empty for those that a new shop begins with.
    hours_said_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    areas_served: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default="{}"
    )
    telegram_channel: Mapped[str | None] = mapped_column(Text)
    logo_key: Mapped[str | None] = mapped_column(Text)
    # Since when the logo is in the private store only, because staff suspended the
    # shop (D-145, `images/copies.py`); empty while buyers can open it.
    logo_public_copy_removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # "Your first steps" (D-147): when the shop first took its sign with the QR code, to
    # print or to send, and when it closed the box.
    sign_taken_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_steps_closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RestDay(Timestamps, Base):
    """A day of rest for everybody, such as Christmas (D-171): no shop's time runs on it, but
    of one that says that it is open. The super administrator enters it in "Settings"; one that
    was entered by mistake is switched off, not deleted."""

    __tablename__ = "rest_days"
    __table_args__ = (
        CheckConstraint(
            "char_length(name_en) between 1 and 80 and char_length(name_am) between 1 and 80",
            name="has_names",
        ),
    )

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    name_en: Mapped[str] = mapped_column(Text, nullable=False)
    name_am: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    updated_by_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class ShopRestDay(Timestamps, Base):
    """What one shop says of a day of rest: that it is open all the same, or not after all."""

    __tablename__ = "shop_rest_days"

    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT"), primary_key=True
    )
    day: Mapped[date] = mapped_column(
        Date, ForeignKey("rest_days.day", ondelete="RESTRICT"), primary_key=True
    )
    is_open: Mapped[bool] = mapped_column(Boolean, nullable=False)
    said_by_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )


class RestDayNews(Base):
    """A shop has been told of a day of rest (D-184): once for the shop and the day."""

    __tablename__ = "rest_day_news"

    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT"), primary_key=True
    )
    day: Mapped[date] = mapped_column(
        Date, ForeignKey("rest_days.day", ondelete="RESTRICT"), primary_key=True
    )
    told_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
