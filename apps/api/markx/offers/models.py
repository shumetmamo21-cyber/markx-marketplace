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
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from markx.core.db import Base, CreatedAt, Timestamps, UUIDPrimaryKey, in_check


class Condition(StrEnum):
    NEW = "new"
    OPEN_BOX = "open_box"
    REFURBISHED = "refurbished"
    USED = "used"


class DigitalDelivery(StrEnum):
    """How a digital item reaches the buyer (D-115): a file MarkX keeps, a
    licence key or code the shop types for each buyer, or the shop's own
    download link."""

    FILE = "file"
    KEY = "key"
    LINK = "link"


class OfferStatus(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    STALE = "stale"
    REMOVED = "removed"


class ReservationStatus(StrEnum):
    HELD = "held"
    COMMITTED = "committed"
    RELEASED = "released"


class MovementReason(StrEnum):
    INITIAL = "initial"
    SELLER_ADJUST = "seller_adjust"
    STAFF_ADJUST = "staff_adjust"
    RESERVE = "reserve"
    RELEASE = "release"
    COMMIT = "commit"
    RETURNED = "returned"  # came back, and the shop says that it is good (D-176)


# One line of a cart or an order takes so many at most (D-215; P-215-2).
MOST_OF_A_LINE = 999


class Offer(UUIDPrimaryKey, Timestamps, Base):
    """One seller's terms for one variant: where sellers meet a product (G.4)."""

    __tablename__ = "offers"
    __table_args__ = (
        in_check("condition", Condition),
        in_check("status", OfferStatus),
        in_check("currency", ("ETB",)),
        CheckConstraint("price_santim > 0", name="price_positive"),
        CheckConstraint("warranty_months between 0 and 120", name="warranty_months_range"),
        CheckConstraint(
            "made_to_order_days is null or made_to_order_days between 1 and 90",
            name="made_to_order_days_range",
        ),
        CheckConstraint(
            f"most_per_order is null or most_per_order between 1 and {MOST_OF_A_LINE}",
            name="most_per_order_range",
        ),
        in_check("digital_delivery", DigitalDelivery),
        # A digital item (D-115) travels no road: it is released when the
        # shop records the payment. Everything else has a way to reach the buyer.
        CheckConstraint(
            "digital_delivery is not null or delivers_by_seller_rider "
            "or delivers_by_partner_courier or offers_shop_collection",
            name="at_least_one_delivery_option",
        ),
        CheckConstraint(
            "digital_delivery is null or (condition = 'new' and made_to_order_days is null "
            "and not delivers_by_seller_rider and not delivers_by_partner_courier "
            "and not offers_shop_collection)",
            name="digital_is_new_and_not_carried",
        ),
        # An offer staff took down stays down until staff lift the hold: no code
        # path can put it back in front of buyers.
        CheckConstraint(
            "removed_by_staff_at is null or status = 'removed'", name="staff_hold_means_removed"
        ),
        # One offer per seller, variant and condition (blueprint D.7, G.8 rule 2).
        UniqueConstraint("seller_id", "variant_id", "condition"),
        Index("ix_offers_variant_live", "variant_id", postgresql_where=text("status = 'active'")),
        Index("ix_offers_seller_status", "seller_id", "status"),
        # What staff took down is looked for on every page of products (D-133).
        Index(
            "ix_offers_variant_taken_down",
            "variant_id",
            postgresql_where=text("removed_by_staff_at is not null"),
        ),
        Index(
            "ix_offers_price_confirmed_live",
            "price_confirmed_at",
            postgresql_where=text("status = 'active'"),
        ),
    )

    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT"), nullable=False
    )
    variant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("product_variants.id", ondelete="RESTRICT"), nullable=False
    )
    condition: Mapped[str] = mapped_column(Text, nullable=False)
    price_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # Of a product in several sizes (D-209): this choice keeps its price when the price of all changes.
    own_price: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    currency: Mapped[str] = mapped_column(Text, nullable=False, server_default="ETB")
    warranty_months: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    warranty_note: Mapped[str | None] = mapped_column(Text)
    delivers_by_seller_rider: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    delivers_by_partner_courier: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    offers_shop_collection: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    # Brought to nobody in another town, whatever the shop says of its other goods (D-180).
    own_town_only: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    price_confirmed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    stock_confirmed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Written by the job that hides products and by nothing else (D-139): when it hid this
    # one, and when it first found it due although its shop had not been warned. Each
    # counts only for a price that was confirmed before it.
    hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    due_unwarned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set when staff take the listing down (AD-03). While it is set the seller
    # cannot list this variant and condition again.
    removed_by_staff_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Earned from proven stock accuracy; skips seller confirmation. Later stage.
    instant_buy: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    # Made after the order, in about this many days (D-114): no stock count is
    # held for it, the buyer says what they want, and the shop gives a date.
    made_to_order_days: Mapped[int | None] = mapped_column(SmallInteger)
    # A digital item (D-115): how it reaches the buyer, or null for anything
    # that is carried or collected. No stock count is held for it.
    digital_delivery: Mapped[str | None] = mapped_column(Text)
    # How many one order may take at most, all sizes together (D-215); null: as many as there are.
    most_per_order: Mapped[int | None] = mapped_column(Integer)

    @property
    def unstocked(self) -> bool:
        """Sold without a stock count: made to order (D-114) or digital (D-115)."""
        return self.made_to_order_days is not None or self.digital_delivery is not None


class DigitalAsset(UUIDPrimaryKey, CreatedAt, Base):
    """What a digital item hands over (D-115): a file MarkX keeps privately,
    or the shop's own download link, kept encrypted. A licence key is not
    here: the shop types one for each buyer when it records the payment.

    Never changed: a new file or link is a new row, and the one it replaces
    gets `replaced_at`. A buyer always gets the one their order was released
    with, so nobody's purchase changes under them."""

    __tablename__ = "digital_assets"
    __table_args__ = (
        in_check("kind", (DigitalDelivery.FILE, DigitalDelivery.LINK)),
        CheckConstraint(
            "(kind = 'file') = (storage_key is not null and file_name is not null "
            "and content_type is not null and size_bytes is not null and sha256 is not null)",
            name="file_has_its_details",
        ),
        CheckConstraint(
            "(kind = 'link') = (link_encrypted is not null)", name="link_has_its_address"
        ),
        CheckConstraint("size_bytes is null or size_bytes > 0", name="size_positive"),
        CheckConstraint(
            "file_name is null or char_length(file_name) between 1 and 120", name="file_name_length"
        ),
        # One current file or link per offer.
        Index(
            "uq_digital_assets_current",
            "offer_id",
            unique=True,
            postgresql_where=text("replaced_at is null"),
        ),
    )

    offer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("offers.id", ondelete="RESTRICT"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    # A file: where it is in private storage, its name, type, size and SHA-256.
    storage_key: Mapped[str | None] = mapped_column(Text)
    file_name: Mapped[str | None] = mapped_column(Text)
    content_type: Mapped[str | None] = mapped_column(Text)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    sha256: Mapped[str | None] = mapped_column(Text)
    # A link: the shop's https address, encrypted with the server key.
    link_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    replaced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OfferPriceHistory(UUIDPrimaryKey, Base):
    """Every price change. Append-only; feeds the price chart (C-21)."""

    __tablename__ = "offer_price_history"
    __table_args__ = (
        CheckConstraint("new_price_santim > 0", name="new_price_positive"),
        CheckConstraint(
            "old_price_santim is null or old_price_santim > 0", name="old_price_positive"
        ),
        Index("ix_offer_price_history_offer_changed", "offer_id", "changed_at"),
    )

    offer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("offers.id", ondelete="RESTRICT"), nullable=False
    )
    old_price_santim: Mapped[int | None] = mapped_column(BigInteger)
    new_price_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    changed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Inventory(Base):
    """Stock per offer. The database guarantees it never oversells (G.8, G.9)."""

    __tablename__ = "inventory"
    __table_args__ = (
        CheckConstraint("on_hand >= 0", name="on_hand_non_negative"),
        CheckConstraint("reserved >= 0", name="reserved_non_negative"),
        CheckConstraint("reserved <= on_hand", name="reserved_within_on_hand"),
        CheckConstraint("low_stock_threshold >= 0", name="low_stock_threshold_non_negative"),
    )

    offer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("offers.id", ondelete="RESTRICT"), primary_key=True
    )
    on_hand: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    reserved: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    low_stock_threshold: Mapped[int] = mapped_column(Integer, nullable=False, server_default="2")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class InventoryReservation(UUIDPrimaryKey, CreatedAt, Base):
    """Stock held for one order line. Always carries an expiry (G.8 rule 8)."""

    __tablename__ = "inventory_reservations"
    __table_args__ = (
        in_check("status", ReservationStatus),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        Index(
            "ix_inventory_reservations_held_expiry",
            "expires_at",
            postgresql_where=text("status = 'held'"),
        ),
        Index("ix_inventory_reservations_offer_id", "offer_id"),
        # One for what was ordered, and at most one for another piece in its place (D-176).
        Index(
            "uq_inventory_reservations_ordered", "order_item_id", unique=True,
            postgresql_where=text("not replacement"),
        ),
        Index(
            "uq_inventory_reservations_replacement", "order_item_id", unique=True,
            postgresql_where=text("replacement and status <> 'released'"),
        ),
    )  # fmt: skip

    offer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("offers.id", ondelete="RESTRICT"), nullable=False
    )
    order_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("order_items.id", ondelete="RESTRICT"),
        nullable=False,
    )
    replacement: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="held")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InventoryMovement(UUIDPrimaryKey, CreatedAt, Base):
    """Stock history. Append-only, and the only way stock changes (G.2)."""

    __tablename__ = "inventory_movements"
    __table_args__ = (
        in_check("reason", MovementReason),
        CheckConstraint("delta_on_hand <> 0 or delta_reserved <> 0", name="changes_something"),
        CheckConstraint("on_hand_after >= 0 and reserved_after >= 0", name="after_non_negative"),
        Index("ix_inventory_movements_offer_created", "offer_id", "created_at"),
    )

    offer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("offers.id", ondelete="RESTRICT"), nullable=False
    )
    delta_on_hand: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    delta_reserved: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    on_hand_after: Mapped[int] = mapped_column(Integer, nullable=False)
    reserved_after: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    reference_type: Mapped[str | None] = mapped_column(Text)
    reference_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class PriceReminder(UUIDPrimaryKey, CreatedAt, Base):
    """One message to a shop about its prices (D-139): at most one a day, and what it
    said. `mailed_at`: when the email to an owner without Telegram was given to the
    mail server, so that it never goes out twice."""

    __tablename__ = "price_reminders"
    __table_args__ = (
        UniqueConstraint("seller_id", "day"),
        in_check(
            "template",
            ("seller.prices_ending", "seller.prices_hidden", "seller.prices_hidden_and_ending"),
        ),
        CheckConstraint("hidden >= 0 and soon >= 0 and hidden + soon > 0", name="says_something"),
        CheckConstraint("(soon > 0) = (first_day is not null)", name="day_with_soon"),
    )

    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT"), nullable=False
    )
    # The day in Addis Ababa.
    day: Mapped[date] = mapped_column(Date, nullable=False)
    template: Mapped[str] = mapped_column(Text, nullable=False)
    hidden: Mapped[int] = mapped_column(Integer, nullable=False)
    soon: Mapped[int] = mapped_column(Integer, nullable=False)
    first_day: Mapped[date | None] = mapped_column(Date)
    mailed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PriceReminderOffer(Base):
    """What a shop was last told about one product (D-139). It counts for the
    confirmation it names: a price confirmed since begins anew."""

    __tablename__ = "price_reminder_offers"
    __table_args__ = (CheckConstraint("days_before between 0 and 90", name="days_before_range"),)

    offer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("offers.id", ondelete="CASCADE"), primary_key=True
    )
    price_confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # 0: that it is hidden; else how many days before it was said.
    days_before: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    # How long a price could stand when it was said, and the day in Addis Ababa on which
    # the first warning since that confirmation was given.
    limit_days: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    first_told_on: Mapped[date] = mapped_column(Date, nullable=False)
    reminder_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("price_reminders.id", ondelete="RESTRICT"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
