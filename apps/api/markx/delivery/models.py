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

from markx.accounts.models import PHONE_PATTERN
from markx.core.db import Base, CreatedAt, Timestamps, UUIDPrimaryKey, in_check

# The ids of the regions and towns that MarkX began with follow from their codes (migration 0069),
# so that Addis Ababa's can stand as the default of a column.
_PLACES = uuid.UUID("5a3f0e52-7c1d-4b7e-9c55-6d61726b7800")
ADDIS_ABABA_TOWN = uuid.uuid5(_PLACES, "town:addis_ababa")
IN_ADDIS_ABABA = text(f"'{ADDIS_ABABA_TOWN}'::uuid")


class DeliveryMode(StrEnum):
    SELLER_RIDER = "seller_rider"
    PARTNER_COURIER = "partner_courier"
    SHOP_COLLECTION = "shop_collection"
    # A bus or another transport (D-180): the shop's own way, never staff's. Nobody rings at a door:
    # the buyer fetches the goods where it arrives, looks at them and tells the shop the code.
    TRANSPORT = "transport"
    # A digital item (D-115): released on MarkX when the shop records the
    # payment, never carried. Free, and never a delivery rate's method.
    DIGITAL = "digital"


class ShipmentStatus(StrEnum):
    PENDING = "pending"
    READY = "ready"
    OUT_FOR_DELIVERY = "out_for_delivery"
    DELIVERED = "delivered"
    DELIVERY_FAILED = "delivery_failed"
    RETURNED = "returned"
    CANCELLED = "cancelled"


MAX_HANDOVER_ATTEMPTS = 5
# The number of a bus company or a driver, as it is written: also a landline or a short number.
COURIER_PHONE = r"^\+?[0-9][0-9 ]{2,19}$"


class Region(UUIDPrimaryKey, CreatedAt, Base):
    """A region of Ethiopia, or one of its two chartered cities (D-180)."""

    __tablename__ = "regions"
    __table_args__ = (
        CheckConstraint("code ~ '^[a-z][a-z0-9_]*$'", name="code_format"),
        CheckConstraint(
            "length(btrim(name_am)) > 0 and length(btrim(name_en)) > 0",
            name="named_in_both_languages",
        ),
    )

    code: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    name_am: Mapped[str] = mapped_column(Text, nullable=False)
    name_en: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")


class Town(UUIDPrimaryKey, CreatedAt, Base):
    """A city or a town (D-180). Every one but Addis Ababa has one zone and one area, with its own
    names, so that an address and an order point to a place in the same way everywhere."""

    __tablename__ = "towns"
    __table_args__ = (
        CheckConstraint("code ~ '^[a-z][a-z0-9_]*$'", name="code_format"),
        CheckConstraint(
            "length(btrim(name_am)) > 0 and length(btrim(name_en)) > 0",
            name="named_in_both_languages",
        ),
        Index("ix_towns_region_id", "region_id"),
        Index(
            "uq_towns_one_other_of_a_region", "region_id", unique=True,
            postgresql_where=text("is_other"),
        ),
    )  # fmt: skip

    region_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("regions.id", ondelete="RESTRICT"), nullable=False
    )
    code: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    name_am: Mapped[str] = mapped_column(Text, nullable=False)
    name_en: Mapped[str] = mapped_column(Text, nullable=False)
    # Other ways to write it, with ";" between: a place is found by them too.
    other_names: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    # "Another place in ...": for whoever does not find the town, and types its name.
    is_other: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    # Staff set prices for its areas, which hold for a shop there that says nothing: Addis Ababa.
    markx_prices: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )


class DeliveryZone(UUIDPrimaryKey, CreatedAt, Base):
    """A part of Addis Ababa with one flat delivery fee per method (blueprint D.13, AD-05), or the
    whole of another town (D-180)."""

    __tablename__ = "delivery_zones"
    __table_args__ = (
        CheckConstraint("code ~ '^[a-z][a-z0-9_]*$'", name="code_format"),
        Index("ix_delivery_zones_town_id", "town_id"),
    )

    code: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    name_am: Mapped[str] = mapped_column(Text, nullable=False)
    name_en: Mapped[str] = mapped_column(Text, nullable=False)
    town_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("towns.id", ondelete="RESTRICT"), nullable=False,
        server_default=IN_ADDIS_ABABA,
    )  # fmt: skip
    city: Mapped[str] = mapped_column(Text, nullable=False, server_default="Addis Ababa")
    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))


class DeliveryArea(UUIDPrimaryKey, CreatedAt, Base):
    """A neighbourhood by the name people say aloud, mapped to a zone (I.7)."""

    __tablename__ = "delivery_areas"
    __table_args__ = (
        UniqueConstraint("zone_id", "name_en"),
        Index("ix_delivery_areas_zone_id", "zone_id"),
    )

    zone_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("delivery_zones.id", ondelete="RESTRICT"), nullable=False
    )
    name_am: Mapped[str] = mapped_column(Text, nullable=False)
    name_en: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))


class DeliveryRate(UUIDPrimaryKey, CreatedAt, Base):
    """The flat fee and promised time for one method into one zone.

    Collection at the shop has no rate: it is always free.
    """

    __tablename__ = "delivery_rates"
    __table_args__ = (
        in_check("method", (DeliveryMode.SELLER_RIDER, DeliveryMode.PARTNER_COURIER)),
        CheckConstraint("fee_santim >= 0", name="fee_non_negative"),
        CheckConstraint("promised_hours > 0", name="promised_hours_positive"),
        UniqueConstraint("zone_id", "method"),
    )

    zone_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("delivery_zones.id", ondelete="RESTRICT"), nullable=False
    )
    method: Mapped[str] = mapped_column(Text, nullable=False)
    fee_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    promised_hours: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))


# Who carries what a shop sends at its own price (D-180).
CARRIERS = (DeliveryMode.SELLER_RIDER, DeliveryMode.TRANSPORT)
CARRIERS_SQL = "('seller_rider', 'transport')"
MOST_DAYS = 30


class ShopDelivery(Base):
    """What a shop says about its deliveries (D-180): into its own town MarkX's prices, its own or
    none; to other towns all of them, only `some` that it names, or none. Who carries it, the price
    and the days. A shop without a row says nothing: `delivery.ways` knows what holds then."""

    __tablename__ = "shop_deliveries"
    __table_args__ = (
        CheckConstraint("own_town in ('markx', 'shop', 'none')", name="own_town_allowed"),
        CheckConstraint(
            f"(own_town = 'shop') = ((own_carrier in {CARRIERS_SQL} and own_fee_santim >= 0"
            f" and own_days between 1 and {MOST_DAYS}) is true)",
            name="own_town_whole",
        ),
        CheckConstraint("other_towns in ('all', 'some', 'none')", name="other_towns_allowed"),
        CheckConstraint(
            f"(other_towns <> 'none') = ((other_carrier in {CARRIERS_SQL}) is true)",
            name="other_towns_carrier",
        ),
        CheckConstraint(
            "(other_towns = 'all') = ((other_fee_santim >= 0"
            f" and other_days between 1 and {MOST_DAYS}) is true)",
            name="other_towns_whole",
        ),
    )

    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT"), primary_key=True
    )
    own_town: Mapped[str] = mapped_column(Text, nullable=False)
    own_carrier: Mapped[str | None] = mapped_column(Text)
    own_fee_santim: Mapped[int | None] = mapped_column(BigInteger)
    own_days: Mapped[int | None] = mapped_column(SmallInteger)
    other_towns: Mapped[str] = mapped_column(Text, nullable=False, server_default="none")
    other_carrier: Mapped[str | None] = mapped_column(Text)
    other_fee_santim: Mapped[int | None] = mapped_column(BigInteger)
    other_days: Mapped[int | None] = mapped_column(SmallInteger)
    said_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    said_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # The one question about products that are for pick-up only (D-182): when the shop first said
    # that it sends, and when it answered, or there was nothing to ask.
    pick_up_asked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pick_up_answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ShopDeliveryPrice(UUIDPrimaryKey, CreatedAt, Base):
    """Another price and other days for one region or one town, or no way there (D-180). The town
    goes before its region, and the region before what holds for every other town."""

    __tablename__ = "shop_delivery_prices"
    __table_args__ = (
        CheckConstraint("(region_id is null) <> (town_id is null)", name="a_region_or_a_town"),
        CheckConstraint(
            f"sends = ((fee_santim >= 0 and days between 1 and {MOST_DAYS}) is true)",
            name="a_price_where_it_sends",
        ),
        Index(
            "uq_shop_delivery_prices_seller_region_id", "seller_id", "region_id", unique=True,
            postgresql_where=text("region_id is not null"),
        ),
        Index(
            "uq_shop_delivery_prices_seller_town_id", "seller_id", "town_id", unique=True,
            postgresql_where=text("town_id is not null"),
        ),
    )  # fmt: skip

    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shop_deliveries.seller_id", ondelete="RESTRICT"),
        nullable=False,
    )
    region_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("regions.id", ondelete="RESTRICT")
    )
    town_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("towns.id", ondelete="RESTRICT")
    )
    sends: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    fee_santim: Mapped[int | None] = mapped_column(BigInteger)
    days: Mapped[int | None] = mapped_column(SmallInteger)


class Shipment(UUIDPrimaryKey, Timestamps, Base):
    """The delivery of one seller order (blueprint G.2, J.10)."""

    __tablename__ = "shipments"
    __table_args__ = (
        in_check("mode", DeliveryMode),
        in_check("status", ShipmentStatus),
        CheckConstraint("fee_santim >= 0", name="fee_non_negative"),
        CheckConstraint(
            f"handover_attempts between 0 and {MAX_HANDOVER_ATTEMPTS}",
            name="handover_attempts_range",
        ),
        CheckConstraint("code_version > 0", name="code_version_positive"),
        CheckConstraint(
            f"rider_phone is null or rider_phone ~ '{PHONE_PATTERN}'", name="rider_phone_format"
        ),
        CheckConstraint(
            f"courier_phone is null or courier_phone ~ '{COURIER_PHONE}'",
            name="courier_phone_format",
        ),
        CheckConstraint(
            "(status = 'delivered') = (delivered_at is not null)", name="delivered_has_time"
        ),
    )

    seller_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("seller_orders.id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
    )
    mode: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    fee_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    promised_hours: Mapped[int | None] = mapped_column(SmallInteger)
    # To another town than the shop's (D-180): then the shop writes with whom it goes, a number to
    # call and the day on which it should arrive, in Addis Ababa's time.
    to_other_town: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    courier_name: Mapped[str | None] = mapped_column(Text)
    courier_phone: Mapped[str | None] = mapped_column(Text)
    arrives_on: Mapped[date | None] = mapped_column(Date)
    rider_name: Mapped[str | None] = mapped_column(Text)
    rider_phone: Mapped[str | None] = mapped_column(Text)
    # The handover code is derived from the server secret, this row's id and
    # this version; raising the version issues a new code. Nothing here reveals it.
    code_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    handover_attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_reason: Mapped[str | None] = mapped_column(Text)


# P-161-1, accepted by the founder (D-164): how long a link for the rider works at most. Longer
# where the goods were promised later (D-180).
RIDER_LINK_HOURS = 72
RIDER_LINK_AT_MOST = 24 * (MOST_DAYS + 1)
# How a link for the rider ended: a newer one took its place, the shop ended it, the rider
# handed the goods over or said that it did not work, or the delivery ended without it.
RIDER_LINK_ENDED = ("replaced", "withdrawn", "handed_over", "not_delivered", "over")


class RiderLink(UUIDPrimaryKey, Base):
    """A link with which the rider sees one delivery and hands it over (S-15, D-161). Its token
    is derived from the server's secret and this row's id, so that the shop can send it once
    more; no column holds it, and only a keyed hash of it finds the row."""

    __tablename__ = "rider_links"
    __table_args__ = (
        in_check("made_by", ("seller", "staff")),
        in_check("ended", RIDER_LINK_ENDED),
        CheckConstraint("(ended is null) = (ended_at is null)", name="how_it_ended_and_when"),
        CheckConstraint("expires_at > created_at", name="expires_later"),
        CheckConstraint(
            f"expires_at <= created_at + interval '{RIDER_LINK_AT_MOST} hours'",
            name="at_most_31_days",
        ),
        # A new link ends the one before.
        Index(
            "uq_rider_links_one_open", "shipment_id", unique=True,
            postgresql_where=text("ended_at is null"),
        ),
        Index("ix_rider_links_shipment_id", "shipment_id"),
    )  # fmt: skip

    shipment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shipments.id", ondelete="RESTRICT"), nullable=False
    )
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True, nullable=False)
    made_by: Mapped[str] = mapped_column(Text, nullable=False)
    made_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended: Mapped[str | None] = mapped_column(Text)
    # The last wrong code with the number of its press: sent once more, because the answer
    # was lost, it is not counted a second time. A keyed hash.
    last_try: Mapped[bytes | None] = mapped_column(LargeBinary)


class TrackingEvent(UUIDPrimaryKey, Base):
    """Delivery history. Append-only (blueprint G.2)."""

    __tablename__ = "tracking_events"
    __table_args__ = (
        in_check("status", ShipmentStatus),
        in_check("source", ("buyer", "seller", "rider", "staff", "system")),
        CheckConstraint(
            f"rider_phone is null or rider_phone ~ '{PHONE_PATTERN}'", name="rider_phone_format"
        ),
        CheckConstraint(
            f"courier_phone is null or courier_phone ~ '{COURIER_PHONE}'",
            name="courier_phone_format",
        ),
        Index("ix_tracking_events_shipment_occurred", "shipment_id", "occurred_at"),
    )

    shipment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("shipments.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # Who the parcel went out with that time (D-164): the shipment itself keeps only the last.
    rider_name: Mapped[str | None] = mapped_column(Text)
    rider_phone: Mapped[str | None] = mapped_column(Text)
    # With whom it went to another town, and when it should arrive (D-180).
    courier_name: Mapped[str | None] = mapped_column(Text)
    courier_phone: Mapped[str | None] = mapped_column(Text)
    arrives_on: Mapped[date | None] = mapped_column(Date)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
