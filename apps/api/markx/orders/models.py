from __future__ import annotations

import uuid
from datetime import date, datetime
from enum import StrEnum
from typing import Any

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
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from markx.accounts.models import LANGUAGES, PHONE_PATTERN
from markx.catalog.units import Unit
from markx.core.codes import ORDER_CODE_PATTERN
from markx.core.db import Base, CreatedAt, Timestamps, UUIDPrimaryKey, in_check
from markx.delivery.models import COURIER_PHONE
from markx.offers.models import MOST_OF_A_LINE, Condition, DigitalDelivery

MAX_QUANTITY_PER_LINE = MOST_OF_A_LINE
# The buyer's note for an item made to order (D-114), in characters.
NOTE_MAX_CHARS = 300  # PROVISIONAL P-114-7
# The length of a keyed hash (HMAC-SHA256) or a token hash (SHA-256).
HASH_BYTES = 32


class PaymentMode(StrEnum):
    DIRECT = "direct"
    PROTECTED_PREPAY = "protected_prepay"
    PROTECTED_AT_DOOR = "protected_at_door"


class SellerOrderStatus(StrEnum):
    PLACED = "placed"
    CONFIRMED = "confirmed"
    PAID = "paid"
    READY = "ready"
    OUT_FOR_DELIVERY = "out_for_delivery"
    DELIVERED = "delivered"
    COMPLETED = "completed"
    DECLINED = "declined"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    DELIVERY_FAILED = "delivery_failed"
    RETURNED = "returned"
    DISPUTED = "disputed"
    REFUNDED = "refunded"


class DirectPaymentMethod(StrEnum):
    CASH = "cash"
    TELEBIRR = "telebirr"
    BANK_TRANSFER = "bank_transfer"
    ETHQR = "ethqr"


class ActorType(StrEnum):
    BUYER = "buyer"
    SELLER = "seller"
    RIDER = "rider"
    STAFF = "staff"
    SYSTEM = "system"


class Cart(UUIDPrimaryKey, Timestamps, Base):
    """The server copy of a cart: a signed-in user's, or an anonymous visitor's."""

    __tablename__ = "carts"
    __table_args__ = (
        CheckConstraint(
            "(user_id is not null) <> (anon_token_hash is not null)", name="exactly_one_owner"
        ),
    )

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )
    anon_token_hash: Mapped[bytes | None] = mapped_column(LargeBinary, unique=True)


class CartItem(UUIDPrimaryKey, CreatedAt, Base):
    __tablename__ = "cart_items"
    __table_args__ = (
        CheckConstraint(f"quantity between 1 and {MAX_QUANTITY_PER_LINE}", name="quantity_range"),
        CheckConstraint("price_seen_santim > 0", name="price_seen_positive"),
        in_check("unit_seen", Unit),
        CheckConstraint(
            f"note is null or char_length(note) between 1 and {NOTE_MAX_CHARS}", name="note_length"
        ),
        UniqueConstraint("cart_id", "offer_id"),
    )

    cart_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("carts.id", ondelete="CASCADE"), nullable=False
    )
    offer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("offers.id", ondelete="CASCADE"), nullable=False
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    # What the buyer last saw, so the cart can say when a price changed (C-06).
    price_seen_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # And what one of it was then (D-215): 900 birr for a kilo is another price than 900 for a piece.
    unit_seen: Mapped[str] = mapped_column(Text, nullable=False, server_default="piece")
    # What the buyer wants made (size, colour, text), for an item made to
    # order (D-114).
    note: Mapped[str | None] = mapped_column(Text)


class Order(UUIDPrimaryKey, CreatedAt, Base):
    """The buyer's whole checkout: the parent order (blueprint D.11, G.5).

    It has no status column. Its status is always derived from its seller orders.

    The buyer is a signed-in account (`buyer_user_id`) or a guest (C-07,
    D-108): a person without Telegram, or anyone while Telegram is blocked,
    who gave a name, a delivery address and a phone number. A guest's number
    is not confirmed, so a guest order belongs to no account and is never
    joined to the account that has the same number: it carries the number
    the guest typed (`guest_phone`), for the limits counted per number, and
    a keyed hash of the network address it came from and the hash of the
    browser's cart secret (as the cart row keeps it), never the address or
    the secret itself.

    An account with no confirmed phone number (made with an email address
    and a password, Telegram not connected; D-119) is no more known than a
    guest, so its orders also carry a keyed hash of the network address they
    came from (`buyer_network_hash`), for the guest limits counted per
    address. An account with a confirmed number carries none.
    """

    __tablename__ = "orders"
    __table_args__ = (
        in_check("payment_mode", PaymentMode),
        in_check("currency", ("ETB",)),
        in_check("channel", ("web", "telegram")),
        in_check("language", LANGUAGES),
        CheckConstraint(f"code ~ '{ORDER_CODE_PATTERN}'", name="code_format"),
        CheckConstraint("items_total_santim > 0", name="items_total_positive"),
        CheckConstraint("delivery_total_santim >= 0", name="delivery_total_non_negative"),
        CheckConstraint(
            "grand_total_santim = items_total_santim + delivery_total_santim",
            name="grand_total_adds_up",
        ),
        # Exactly one buyer: an account or a guest, never both, never neither (D-108).
        # Neither once a guest's order was forgotten at the guest's wish (D-204).
        CheckConstraint(
            "(buyer_user_id is null) <> (guest_phone is null) "
            "or (forgotten_at is not null and guest_phone is null)",
            name="one_buyer",
        ),
        CheckConstraint(
            f"guest_phone is null or guest_phone ~ '{PHONE_PATTERN}'",
            name="guest_phone_international_format",
        ),
        # C-07: a guest pays at the door only, never in advance (D-108).
        CheckConstraint(
            "guest_phone is null or payment_mode = 'direct'", name="guest_pays_at_the_door"
        ),
        CheckConstraint(
            "(guest_phone is null) = (guest_network_hash is null) "
            "and (guest_phone is null) = (guest_browser_hash is null)",
            name="guest_keys_with_guest",
        ),
        CheckConstraint(
            f"(guest_network_hash is null or octet_length(guest_network_hash) = {HASH_BYTES}) "
            f"and (guest_browser_hash is null or octet_length(guest_browser_hash) = {HASH_BYTES})",
            name="guest_key_lengths",
        ),
        # D-119: only an account's order carries `buyer_network_hash`.
        CheckConstraint(
            "buyer_network_hash is null or (buyer_user_id is not null "
            f"and octet_length(buyer_network_hash) = {HASH_BYTES})",
            name="buyer_network_hash_of_an_account",
        ),
        CheckConstraint(
            f"(browser_hash is null or octet_length(browser_hash) = {HASH_BYTES}) and"
            " (confirmed_phone_hash is null or"
            f" (octet_length(confirmed_phone_hash) = {HASH_BYTES} and number_confirmed is true))",
            name="browser_and_number_hashes",
        ),
        # A digital order (D-115) goes to no address: it has no delivery zone
        # and no delivery fee, and it belongs to an account, because only the
        # signed-in buyer may download what it releases. Everything else is
        # delivered to, or collected in, a zone.
        CheckConstraint(
            "is_digital or delivery_zone_id is not null", name="carried_order_has_a_zone"
        ),
        CheckConstraint(
            "not is_digital or (delivery_zone_id is null and delivery_total_santim = 0 "
            "and buyer_user_id is not null)",
            name="digital_order_shape",
        ),
        # The same submission sent twice creates one order (D.10). Scoped to the
        # buyer, so one person's key can never return another person's order.
        UniqueConstraint("buyer_user_id", "idempotency_key"),
        Index("ix_orders_buyer_created", "buyer_user_id", "created_at"),
        # A guest's key is scoped to the browser that sent it (D-108).
        Index(
            "uq_orders_guest_browser_idempotency_key",
            "guest_browser_hash",
            "idempotency_key",
            unique=True,
            postgresql_where=text("guest_browser_hash is not null"),
        ),
        Index(
            "ix_orders_guest_phone",
            "guest_phone",
            postgresql_where=text("guest_phone is not null"),
        ),
        Index(
            "ix_orders_guest_network_hash",
            "guest_network_hash",
            postgresql_where=text("guest_network_hash is not null"),
        ),
        Index(
            "ix_orders_buyer_network_hash",
            "buyer_network_hash",
            postgresql_where=text("buyer_network_hash is not null"),
        ),
        Index(
            "ix_orders_browser_hash",
            "browser_hash",
            postgresql_where=text("browser_hash is not null"),
        ),
        Index(
            "ix_orders_confirmed_phone_hash",
            "confirmed_phone_hash",
            postgresql_where=text("confirmed_phone_hash is not null"),
        ),
    )

    code: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    # Empty for a guest's order (C-07, D-108).
    buyer_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    # The guest's phone number as typed and normalised, NOT confirmed (D-108).
    guest_phone: Mapped[str | None] = mapped_column(Text)
    # A keyed hash (HMAC) of the network address the guest order came from,
    # and the SHA-256 of the guest browser's cart secret, as `carts` keeps it
    # (it scopes the idempotency key).
    guest_network_hash: Mapped[bytes | None] = mapped_column(LargeBinary)
    guest_browser_hash: Mapped[bytes | None] = mapped_column(LargeBinary)
    # D-119: for an account with no confirmed phone number only, a keyed hash
    # of the network address the order came from; never the address.
    buyer_network_hash: Mapped[bytes | None] = mapped_column(LargeBinary)
    # D-208: the browser that placed an order of somebody whose number nobody confirmed (a guest, or
    # such an account), as a keyed hash of its cookie.
    browser_hash: Mapped[bytes | None] = mapped_column(LargeBinary)
    # A keyed hash of the number that Telegram confirmed for this order (`orders/number.py`): it
    # counts for that number, and not for the network address it came from.
    confirmed_phone_hash: Mapped[bytes | None] = mapped_column(LargeBinary)
    # Whether anybody confirmed the number that stands on the order. None: an order from before.
    number_confirmed: Mapped[bool | None] = mapped_column(Boolean)
    payment_mode: Mapped[str] = mapped_column(Text, nullable=False)
    currency: Mapped[str] = mapped_column(Text, nullable=False, server_default="ETB")
    items_total_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    delivery_total_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    grand_total_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # A copy of the address as it was when the order was placed.
    address_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    # Empty for a digital order (D-115), which goes to no address.
    delivery_zone_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("delivery_zones.id", ondelete="RESTRICT")
    )
    # Every line is a digital item (D-115): nothing is carried, and the
    # address copy holds only the buyer's name and phone number.
    is_digital: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    channel: Mapped[str] = mapped_column(Text, nullable=False, server_default="web")
    language: Mapped[str] = mapped_column(Text, nullable=False, server_default="am")
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False)
    # When the buyer's name, number and place were taken off, at the buyer's wish (D-204). The order
    # stays in the books; its links open nothing any more.
    forgotten_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# Of a shop's part of an order: something is still to come, the goods or the payment. Word for word what
# its index holds, so that PostgreSQL sees that the index has all of them.
NOT_DONE = (
    "seller_orders.status in ('placed', 'confirmed', 'ready', 'paid', 'out_for_delivery', "
    "'delivery_failed') or (seller_orders.status in ('delivered', 'completed') "
    "and seller_orders.paid_at is null)"
)


class SellerOrder(UUIDPrimaryKey, Timestamps, Base):
    """One seller's part of an order, with its own status and money trail."""

    __tablename__ = "seller_orders"
    __table_args__ = (
        in_check("status", SellerOrderStatus),
        in_check("paid_method", DirectPaymentMethod),
        CheckConstraint("items_total_santim > 0", name="items_total_positive"),
        CheckConstraint("delivery_fee_santim >= 0", name="delivery_fee_non_negative"),
        CheckConstraint("commission_santim >= 0", name="commission_non_negative"),
        CheckConstraint("answer_minutes >= 0", name="answer_minutes_not_negative"),
        CheckConstraint(
            "given_back_santim >= 0 and given_back_santim <= total_santim and "
            "(given_back_santim = 0 or status = 'refunded' or (status = 'completed' and "
            "given_back_santim < items_total_santim))",
            name="given_back_fits",
        ),
        CheckConstraint(
            "total_santim = items_total_santim + delivery_fee_santim", name="total_adds_up"
        ),
        CheckConstraint("(paid_at is null) = (paid_method is null)", name="paid_fields_together"),
        # The date the shop promised for something made to order (D-114),
        # given when it confirms.
        CheckConstraint(
            "ready_by is null or confirmed_at is not null", name="ready_by_once_confirmed"
        ),
        # A part the buyer paid for never ends undelivered without its money
        # being settled by staff (D-086). In Release 1 nothing moves money, so
        # no such end exists at all.
        CheckConstraint(
            "paid_at is null or status not in ('declined', 'expired', 'cancelled', 'returned')",
            name="paid_order_not_ended_undelivered",
        ),
        # One seller order per order and seller (G.8 rule 2).
        UniqueConstraint("order_id", "seller_id"),
        Index("ix_seller_orders_seller_status", "seller_id", "status"),
        Index("ix_seller_orders_status_deadline", "status", "response_deadline"),
        # The few among all orders that are not over, or not paid (D-193): the staff's orders desk.
        Index("ix_seller_orders_not_done", "id", postgresql_where=text(NOT_DONE)),
    )

    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="placed")
    items_total_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    delivery_fee_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    total_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    commission_santim: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    # What the shop gave the buyer back when a problem ended with it (D-176): all of it, with the
    # delivery, or a part of the price of the goods.
    given_back_santim: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    response_deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    problem_window_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Direct orders: the seller records how and when the buyer paid them (D.12).
    paid_method: Mapped[str | None] = mapped_column(Text)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_reason: Mapped[str | None] = mapped_column(Text)
    # When an item made to order will be ready, as the shop promised (D-114).
    ready_by: Mapped[date | None] = mapped_column(Date)
    # How many minutes of its own open time the shop needed to accept (D-171). Empty for one that
    # was accepted before; then the clock counts, as before.
    answer_minutes: Mapped[int | None] = mapped_column(Integer)


class OrderItem(UUIDPrimaryKey, Base):
    """A purchased line. It keeps its own copy of everything it shows.

    Order lines never read live catalogue data (G.8 rule 4): a seller may edit
    or remove a product tomorrow, and this line must still say what was bought.
    """

    __tablename__ = "order_items"
    __table_args__ = (
        in_check("condition", Condition),
        CheckConstraint(f"quantity between 1 and {MAX_QUANTITY_PER_LINE}", name="quantity_range"),
        CheckConstraint("unit_price_santim > 0", name="unit_price_positive"),
        in_check("unit", Unit),
        CheckConstraint(
            "line_total_santim = unit_price_santim * quantity", name="line_total_adds_up"
        ),
        CheckConstraint("commission_bps between 0 and 10000", name="commission_bps_range"),
        CheckConstraint(
            f"buyer_note is null or char_length(buyer_note) between 1 and {NOTE_MAX_CHARS}",
            name="buyer_note_length",
        ),
        CheckConstraint(
            "made_to_order_days is null or made_to_order_days between 1 and 90",
            name="made_to_order_days_range",
        ),
        CheckConstraint(
            "commission_cap_santim is null or commission_cap_santim >= 0",
            name="commission_cap_non_negative",
        ),
        # A cap is applied per rule (D-099), so a capped line names its rule.
        CheckConstraint(
            "commission_cap_santim is null or commission_rule_id is not null",
            name="commission_cap_has_rule",
        ),
        in_check("digital_delivery", DigitalDelivery),
        # A digital line (D-115) is one copy, released once: with the file or
        # link it was released with, or the key the shop typed (encrypted).
        CheckConstraint("digital_delivery is null or quantity = 1", name="digital_is_one_copy"),
        CheckConstraint(
            "digital_released_at is null or digital_delivery is not null",
            name="released_only_if_digital",
        ),
        CheckConstraint(
            "digital_released_at is null or (case digital_delivery "
            "when 'key' then digital_key_encrypted is not null and digital_asset_id is null "
            "else digital_asset_id is not null and digital_key_encrypted is null end)",
            name="released_with_what_it_hands_over",
        ),
        CheckConstraint(
            "digital_released_at is not null or "
            "(digital_asset_id is null and digital_key_encrypted is null)",
            name="nothing_handed_over_before_release",
        ),
        Index("ix_order_items_seller_order_id", "seller_order_id"),
        Index("ix_order_items_offer_id", "offer_id"),
        # How often a product was sold, for its search entry (D-193).
        Index("ix_order_items_product_id", "product_id"),
    )

    seller_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("seller_orders.id", ondelete="RESTRICT"), nullable=False
    )
    offer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("offers.id", ondelete="RESTRICT"), nullable=False
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    variant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("product_variants.id", ondelete="RESTRICT"), nullable=False
    )
    title_am: Mapped[str] = mapped_column(Text, nullable=False)
    title_en: Mapped[str] = mapped_column(Text, nullable=False)
    variant_label_am: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    variant_label_en: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    image_key: Mapped[str | None] = mapped_column(Text)
    condition: Mapped[str] = mapped_column(Text, nullable=False)
    warranty_months: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    unit_price_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    # Pieces, or kilos and so on, as it was sold then (D-215).
    unit: Mapped[str] = mapped_column(Text, nullable=False, server_default="piece")
    line_total_santim: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # The fee rate in force when the order was placed; never recalculated (D.19).
    commission_bps: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    # The rule that rate came from and its cap per order, copied with it (D-099):
    # the fee on this part's lines of one rule never exceeds that cap. Empty
    # when no rule applied, and on lines placed before D-099.
    commission_rule_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("commission_rules.id", ondelete="RESTRICT")
    )
    commission_cap_santim: Mapped[int | None] = mapped_column(BigInteger)
    # Serial number or IMEI, recorded at dispatch for phones (D.6, D.22).
    serial_number: Mapped[str | None] = mapped_column(Text)
    # An item made to order (D-114): what the buyer asked for, and the days
    # the offer said, both as they were when the order was placed.
    buyer_note: Mapped[str | None] = mapped_column(Text)
    made_to_order_days: Mapped[int | None] = mapped_column(SmallInteger)
    # A digital item (D-115): how it reaches the buyer, copied at ordering;
    # then, once the shop records the payment, when it was released and what
    # with: the file or link (`digital_assets`), or the key the shop typed,
    # encrypted with the server key.
    digital_delivery: Mapped[str | None] = mapped_column(Text)
    digital_released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    digital_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("digital_assets.id", ondelete="RESTRICT")
    )
    digital_key_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary)


class OrderStatusEvent(UUIDPrimaryKey, Base):
    """Every status change, with who, when and why. Append-only (D.23 rule 5)."""

    __tablename__ = "order_status_events"
    __table_args__ = (
        in_check("to_status", SellerOrderStatus),
        in_check("actor_type", ActorType),
        Index("ix_order_status_events_seller_order_occurred", "seller_order_id", "occurred_at"),
    )

    seller_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("seller_orders.id", ondelete="RESTRICT"), nullable=False
    )
    from_status: Mapped[str | None] = mapped_column(Text)
    to_status: Mapped[str] = mapped_column(Text, nullable=False)
    actor_type: Mapped[str] = mapped_column(Text, nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    reason: Mapped[str | None] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ReminderKind(StrEnum):
    # The seller has not answered and the response deadline is close (D-092).
    RESPONSE_DEADLINE = "response_deadline"
    # The shop has opened, and heard of the orders that came while it was closed (D-184).
    SHOP_OPENED = "shop_opened"
    # Goods that wait at the shop: two days after they were packed, and two before the end (D-184).
    PICK_UP_WAITS = "pick_up_waits"
    PICK_UP_LAST_DAYS = "pick_up_last_days"
    # Accepted, and not sent in the time that was promised (D-184).
    NOT_SENT_IN_TIME = "not_sent_in_time"


class SellerOrderReminder(Base):
    """A reminder already sent about one seller order (D-092). The primary key
    makes "once" a database rule: the job inserts the row in the same
    transaction as the notifications, and a second insert does nothing."""

    __tablename__ = "seller_order_reminders"
    __table_args__ = (in_check("kind", ReminderKind),)

    seller_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("seller_orders.id", ondelete="RESTRICT"), primary_key=True
    )
    kind: Mapped[str] = mapped_column(Text, primary_key=True)
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class DigitalPayment(Timestamps, Base):
    """How the buyer of an accepted digital part pays the shop (D-132): where
    they were told to pay, kept with the order, and whether they asked MarkX
    for help because the shop does not record it. MarkX moves no money: only
    the shop's own record releases the item (D-115)."""

    __tablename__ = "digital_payments"
    __table_args__ = (
        CheckConstraint(
            "(problem_reported_at is null) = (problem_text is null)", name="problem_and_its_words"
        ),
        CheckConstraint(
            "(looked_at is null) = (looked_by_user_id is null)", name="looked_at_by_somebody"
        ),
        CheckConstraint(
            "problem_reported_at is not null or (looked_at is null and ended_by_staff_at is null)",
            name="staff_act_on_a_report",
        ),
        Index(
            "ix_digital_payments_problem",
            "problem_reported_at",
            postgresql_where=text("problem_reported_at is not null"),
        ),
    )

    seller_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("seller_orders.id", ondelete="RESTRICT"), primary_key=True
    )
    # Null for a part accepted before shops wrote where buyers pay.
    account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("seller_buyer_payment_accounts.id", ondelete="RESTRICT")
    )
    problem_reported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    problem_text: Mapped[str | None] = mapped_column(Text)
    # What MarkX staff did about the report (D-135): never a payment, never the item.
    looked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    looked_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    ended_by_staff_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ClaimAnswer(StrEnum):
    NOT_RECEIVED = "not_received"


class PaymentClaim(UUIDPrimaryKey, Base):
    """The buyer of a digital part said "I have paid" (D-132): the way of
    paying and the payment's reference. The buyer's word only; it releases
    nothing. Correcting the reference writes another row, so what was said
    before stays."""

    __tablename__ = "payment_claims"
    __table_args__ = (
        in_check("method", DirectPaymentMethod),
        in_check("answer", ClaimAnswer),
        CheckConstraint("method <> 'cash'", name="not_cash"),
        CheckConstraint(
            "(answer is null) = (answered_at is null)"
            " and (answer is null) = (answered_by_user_id is null)",
            name="answer_fields_together",
        ),
        Index("ix_payment_claims_seller_order", "seller_order_id", "claimed_at"),
    )

    seller_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("digital_payments.seller_order_id", ondelete="RESTRICT"),
        nullable=False,
    )
    method: Mapped[str] = mapped_column(Text, nullable=False)
    reference: Mapped[str] = mapped_column(Text, nullable=False)
    claimed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    answer: Mapped[str | None] = mapped_column(Text)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    answered_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )


class ReceivedCause(StrEnum):
    """Why the buyer was asked whether they got the order (D-134)."""

    FAILED = "failed"  # the shop marked the delivery as failed
    RETURNED = "returned"  # the shop marked it as gone back
    NOT_MARKED = "not_marked"  # nobody marked it, and it ended by itself
    ON_THE_ROAD = "on_the_road"  # the shop sent it out, and nothing more was heard


class ReceivedAnswer(StrEnum):
    YES = "yes"
    NO = "no"


class ReceivedDecision(StrEnum):
    DELIVERED = "delivered"
    NOT_DELIVERED = "not_delivered"


class PhoneConfirmation(Base):
    """The buyer could not show the code and confirmed by phone (D-183): whom MarkX's staff reached
    and at which number, once for a part. It stays as it was written."""

    __tablename__ = "phone_confirmations"
    __table_args__ = (
        # Empty once the buyer has deleted the account or the order (D-204).
        CheckConstraint(f"phone ~ '{COURIER_PHONE}' or phone = ''", name="phone_format"),
        CheckConstraint("length(btrim(reached)) between 2 and 120", name="reached_said"),
        CheckConstraint(
            "status_before in ('ready', 'out_for_delivery', 'delivery_failed')",
            name="status_before_allowed",
        ),
    )

    seller_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("seller_orders.id", ondelete="RESTRICT"), primary_key=True
    )
    reached: Mapped[str] = mapped_column(Text, nullable=False)
    phone: Mapped[str] = mapped_column(Text, nullable=False)
    status_before: Mapped[str] = mapped_column(Text, nullable=False)
    confirmed_by_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ReceivedQuestion(UUIDPrimaryKey, Base):
    """ "Did you get this order?" (D-134): asked of the buyer once for each
    attempt at a delivery that the shop says did not succeed, or that nobody
    marked. The buyer's answer and what staff decide stand here, beside what
    the shop said, which stays as it is."""

    __tablename__ = "received_questions"
    __table_args__ = (
        in_check("cause", ReceivedCause),
        in_check("answer", ReceivedAnswer),
        in_check("decision", ReceivedDecision),
        in_check("said_by", ("seller", "rider")),
        CheckConstraint("number > 0", name="number_positive"),
        CheckConstraint("answer_until > asked_at", name="time_to_answer"),
        CheckConstraint("(answer is null) = (answered_at is null)", name="answer_and_its_time"),
        CheckConstraint(
            "(decision is null) = (decided_at is null)"
            " and (decision is null) = (decided_by_user_id is null)"
            " and (decision is null) = (decision_reason is null)",
            name="decision_fields_together",
        ),
        # Nobody but the buyer can bring an order before staff this way.
        CheckConstraint("decision is null or answer = 'yes'", name="only_a_yes_is_decided"),
        UniqueConstraint("seller_order_id", "number"),
        # A sale is found out once.
        Index(
            "uq_received_questions_delivered",
            "seller_order_id",
            unique=True,
            postgresql_where=text("decision = 'delivered'"),
        ),
        Index(
            "ix_received_questions_waiting",
            "answered_at",
            postgresql_where=text("answer = 'yes' and decision is null"),
        ),
    )

    seller_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("seller_orders.id", ondelete="RESTRICT"), nullable=False
    )
    number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    cause: Mapped[str] = mapped_column(Text, nullable=False)
    # Who said that the delivery did not work (D-164); of a question from before, nobody knows.
    said_by: Mapped[str | None] = mapped_column(Text)
    asked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    answer_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    answer: Mapped[str | None] = mapped_column(Text)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision: Mapped[str | None] = mapped_column(Text)
    decision_reason: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    # The shop hears of a "yes" once, however often it is corrected.
    shop_told_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OrderMessage(UUIDPrimaryKey, Base):
    """What staff, the buyer and the shop write to each other about a part that
    waits for staff (D-134). All three read all of it."""

    __tablename__ = "order_messages"
    __table_args__ = (
        in_check("author_type", ("buyer", "seller", "staff")),
        CheckConstraint("length(btrim(body)) > 0", name="body_present"),
        # Only a guest has no account.
        CheckConstraint(
            "author_user_id is not null or author_type = 'buyer'", name="author_is_somebody"
        ),
        Index("ix_order_messages_seller_order", "seller_order_id", "created_at"),
        Index(
            "uq_order_messages_author_key",
            "seller_order_id",
            "author_type",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key is not null"),
        ),
    )

    seller_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("seller_orders.id", ondelete="RESTRICT"), nullable=False
    )
    author_type: Mapped[str] = mapped_column(Text, nullable=False)
    author_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KeptChannel(StrEnum):
    TELEGRAM = "telegram"
    PHONE = "phone"  # on the phone itself (D-203)
    EMAIL = "email"


class KeptStop(StrEnum):
    STOPPED = "stopped"  # whoever keeps the order wants to hear nothing more of it
    NOT_MINE = "not_mine"  # the address belongs to somebody who ordered nothing


class KeptOrder(UUIDPrimaryKey, Base):
    """Where the buyer without an account keeps an order (D-167): in one Telegram account, at one
    email address, or both. Nobody confirmed either; they belong to this order alone, and to no
    MarkX account, also where an account has the same Telegram or address. The daily clean-up
    takes both off once the order has been over for a while (`forgotten_at`)."""

    __tablename__ = "kept_orders"
    __table_args__ = (
        in_check("channel", KeptChannel),
        in_check("stop_reason", KeptStop),
        in_check("language", LANGUAGES),
        CheckConstraint(
            "(telegram_id is not null) = (channel = 'telegram' and forgotten_at is null)",
            name="telegram_while_kept",
        ),
        CheckConstraint(
            "(email is not null) = (channel = 'email' and forgotten_at is null)"
            " and (email is null) = (email_ref is null)",
            name="email_while_kept",
        ),
        CheckConstraint(
            f"email_ref is null or octet_length(email_ref) = {HASH_BYTES}", name="email_ref_length"
        ),
        CheckConstraint("(stopped_at is null) = (stop_reason is null)", name="stop_has_a_reason"),
        CheckConstraint(
            "by_mail_version is null or channel in ('telegram', 'phone')",
            name="by_mail_only_in_telegram",
        ),
        CheckConstraint(
            "phone_id is null or (channel = 'phone' and forgotten_at is null)",
            name="phone_while_kept",
        ),
        CheckConstraint("cardinality(address_refs) <= 3", name="three_addresses"),
        UniqueConstraint("order_id", "channel"),
        Index(
            "ix_kept_orders_telegram_id",
            "telegram_id",
            postgresql_where=text("telegram_id is not null"),
        ),
        Index("ix_kept_orders_phone_id", "phone_id", postgresql_where=text("phone_id is not null")),
        Index("ix_kept_orders_email", "email", postgresql_where=text("email is not null")),
        Index(
            "ix_kept_orders_email_ref", "email_ref", postgresql_where=text("email_ref is not null")
        ),
    )

    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    telegram_id: Mapped[int | None] = mapped_column(BigInteger)
    email: Mapped[str | None] = mapped_column(Text)
    # A keyed hash, for counting how many emails one address gets.
    email_ref: Mapped[bytes | None] = mapped_column(LargeBinary)
    language: Mapped[str] = mapped_column(Text, nullable=False)
    # The address was typed wrongly and corrected, the last time.
    corrected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stop_reason: Mapped[str | None] = mapped_column(Text)
    forgotten_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # By email: which links in the emails of this order work. A corrected address, or "This is not
    # mine", begins the next version, and every earlier link has ended (D-174).
    link_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    # On a phone: which one. Empty again once that phone is not reached any more (D-203).
    phone_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("phones.id", ondelete="SET NULL")
    )
    # In Telegram or on a phone: kept there from the page behind such a link. It ends with that link.
    by_mail_version: Mapped[int | None] = mapped_column(Integer)
    # By email: a keyed hash of every address the order was ever sent to, corrected ones included
    # (D-190), for as long as it can be kept. The clean-up takes them away with the address.
    address_refs: Mapped[list[bytes]] = mapped_column(
        ARRAY(LargeBinary), nullable=False, server_default=text("'{}'::bytea[]")
    )


class OrderEmailRefusal(Base):
    """Somebody said "This is not mine" in an email about an order without an account (D-167): for
    a while nothing of this kind goes to that address, whoever types it. A keyed hash of the
    address, and when; the daily clean-up takes it away."""

    __tablename__ = "order_email_refusals"
    __table_args__ = (
        CheckConstraint(f"octet_length(email_ref) = {HASH_BYTES}", name="email_ref_length"),
    )

    email_ref: Mapped[bytes] = mapped_column(LargeBinary, primary_key=True)
    refused_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KeptNewsStatus(StrEnum):
    PENDING = "pending"  # not tried yet, or certainly not taken and tried again later
    SENDING = "sending"  # being handed over: one that is found so later may have gone out
    ACCEPTED = "accepted"
    SKIPPED = "skipped"
    FAILED = "failed"
    UNKNOWN = "unknown"


class KeptOrderNews(UUIDPrimaryKey, Base):
    """One message to whoever keeps an order (D-167): its delivery record, written before Telegram
    or the mail server hears anything, so that nothing goes out twice. Never its words, a number
    or an address."""

    __tablename__ = "kept_order_news"
    __table_args__ = (
        in_check("status", KeptNewsStatus),
        CheckConstraint("reason is null or length(reason) <= 64", name="reason_length"),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        Index("ix_kept_order_news_kept", "kept_order_id", "created_at"),
        Index("ix_kept_order_news_updated", "updated_at"),
    )

    kept_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("kept_orders.id", ondelete="CASCADE"), nullable=False
    )
    template: Mapped[str] = mapped_column(Text, nullable=False)
    # Empty for the link of the order itself.
    seller_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("seller_orders.id", ondelete="RESTRICT")
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    reason: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class NumberState(StrEnum):
    ASKED = "asked"  # the link was made
    OPENED = "opened"  # the bot asked for the number
    CONFIRMED = "confirmed"
    ANOTHER = "another_number"  # the one in Telegram is not the one of the order


class NumberProof(UUIDPrimaryKey, Base):
    """A phone number that somebody confirms in Telegram for an order without an account, or with one
    that has no confirmed number (D-208). It holds for this browser and this number alone, and is no
    account and no sign-in. `telegram_id` stands there only until the number has come."""

    __tablename__ = "number_proofs"
    __table_args__ = (
        in_check("state", NumberState),
        CheckConstraint(
            f"octet_length(browser_hash) = {HASH_BYTES} and"
            f" (token_hash is null or octet_length(token_hash) = {HASH_BYTES})",
            name="hash_lengths",
        ),
        CheckConstraint(f"phone ~ '{PHONE_PATTERN}'", name="phone_international_format"),
        CheckConstraint(
            "(state = 'confirmed') = (confirmed_at is not null)", name="confirmed_has_its_time"
        ),
        CheckConstraint(
            "state <> 'confirmed' or phone is not null", name="confirmed_has_its_number"
        ),
        Index("ix_number_proofs_browser_hash", "browser_hash"),
        Index(
            "ix_number_proofs_telegram_id",
            "telegram_id",
            postgresql_where=text("telegram_id is not null"),
        ),
    )

    browser_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    token_hash: Mapped[bytes | None] = mapped_column(LargeBinary, unique=True)
    # Empty while a page waits for it that was asked before anything was typed (D-215).
    phone: Mapped[str | None] = mapped_column(Text)
    # Since when this browser has typed it too. Until then others that are typed there are counted: whoever
    # sent the link to somebody else must not find out that person's number (`number.MOST_WRONG`).
    typed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    wrong_numbers: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    wrong_last: Mapped[bytes | None] = mapped_column(LargeBinary)
    state: Mapped[str] = mapped_column(Text, nullable=False)
    telegram_id: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
