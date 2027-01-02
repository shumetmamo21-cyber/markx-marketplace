from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from markx.catalog.units import UnitCode
from markx.core.schemas import ApiModel, IdempotencyKey, PhoneText, ShortText
from markx.delivery.schemas import PlaceName
from markx.offers.schemas import RankedOfferOut
from markx.orders.models import MAX_QUANTITY_PER_LINE, NOTE_MAX_CHARS
from markx.sellers.opening_schemas import OpeningOut, WeekHours

# "digital" (D-115): released on MarkX when the shop records the payment.
DeliveryMethod = Literal[
    "seller_rider", "partner_courier", "shop_collection", "digital", "transport"
]
DigitalKind = Literal["file", "key", "link"]
DigitalKey = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
PaymentMethod = Literal["cash", "telebirr", "bank_transfer", "ethqr"]
StoreSlug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=60)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class CartItemIn(ApiModel):
    quantity: Annotated[int, Field(ge=1, le=MAX_QUANTITY_PER_LINE)]
    # Made to order only (D-114): what the buyer wants made (size, colour,
    # text). Left out, a line already in the cart keeps its note; null or
    # blank removes it.
    note: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=NOTE_MAX_CHARS)] | None
    ) = None
    # "Add to cart" on the product page (D-123): a line already in the cart
    # keeps the larger quantity. The cart itself sets the exact number.
    keep_larger: bool | None = None


class ReorderLineOut(ApiModel):
    """An item of the order now in the cart, at today's price."""

    offer_id: uuid.UUID
    title: str
    # The language of the title, where it is not the one that was asked for (D-150).
    title_lang: Literal["am", "en"] | None
    variant_label: str
    quantity: int
    # Pieces, or kilos and so on (D-215).
    unit: UnitCode
    unit_price_santim: int
    # What the order paid for one; shown beside today's price, never charged.
    paid_unit_price_santim: int
    paid_unit: UnitCode


class ReorderMissingOut(ApiModel):
    """An item of the order that could not go back in the cart."""

    offer_id: uuid.UUID
    title: str
    title_lang: Literal["am", "en"] | None
    variant_label: str
    # The product's page, for another shop's offer; null when it is not shown.
    product_slug: str | None
    reason: Literal["offer_unavailable", "cart_full", "shop_takes_no_orders", "choice_needed"]


class ReorderOut(ApiModel):
    """Order again (C-19): what went back in the cart, and what did not."""

    order_id: uuid.UUID
    order_code: str
    added: list[ReorderLineOut]
    missing: list[ReorderMissingOut]


class CustomerOrderOut(ApiModel):
    seller_order_id: uuid.UUID
    order_code: str
    status: str
    delivery_method: str
    placed_at: datetime
    total_santim: int


class SellerCustomerOut(ApiModel):
    """One person the shop has served (S-11): only what its own order pages
    already show it, from the orders whose buyer details it can see now."""

    phone: str
    name: str
    # The delivery area of their latest order.
    area_name: str
    orders: int
    completed_orders: int
    first_order_at: datetime
    last_order_at: datetime
    # Their latest orders with this shop, newest first.
    recent_orders: list[CustomerOrderOut]


class CartItemOut(ApiModel):
    offer_id: uuid.UUID
    product_slug: str
    product_name: str
    # The product's first photo (D-113).
    thumb_url: str | None
    # The version in the cart, so that its link opens that one (D-124).
    variant_id: uuid.UUID
    variant_attributes: dict[str, Any]
    # "Black · 128 GB", as the product page shows it.
    variant_label: str
    condition: str
    warranty_months: int
    quantity: int
    # What one of it is: a piece, a kilo and so on (D-215).
    unit: UnitCode
    price_santim: int
    # What the buyer saw when the line was added or last accepted.
    price_seen_santim: int
    unit_seen: UnitCode
    price_changed: bool
    line_total_santim: int
    # "In stock", and five at most; where the line wants more than there are, how many there are (D-215).
    available: int
    # How many the shop gives in one order at most, all sizes together; null: as many as it has.
    most_per_order: int | None
    # Made to order (D-114): the days the shop needs, and the buyer's words.
    made_to_order_days: int | None = None
    note: str | None = None
    # A digital item (D-115): "file", "key" or "link". One copy per line.
    digital_delivery: DigitalKind | None = None
    # Why the line cannot be ordered right now, or null.
    problem: str | None
    # A shop's part travels as one parcel (D-181): this product is not brought to the buyer's place,
    # and without it the shop brings the rest.
    stops_delivery: bool = False


class DeliveryOptionOut(ApiModel):
    method: str
    fee_santim: int
    promised_hours: int | None
    # The shop stands in another town than the buyer (D-180).
    to_other_town: bool = False


class CartGroupOut(ApiModel):
    store_slug: str
    store_name: str
    seller_verification_level: int
    items_total_santim: int
    # Where the shop stands (D-180).
    town_name_am: str
    town_name_en: str
    # Null until a delivery zone is given.
    delivery_options: list[DeliveryOptionOut] | None
    # Every line of the shop can be picked up there (D-187), told without a zone too: whoever picks
    # everything up is asked for no place.
    can_collect: bool = False
    # When the shop answers, if it has said its hours (D-171).
    opening: OpeningOut | None = None
    items: list[CartItemOut]


class CartOut(ApiModel):
    line_count: int
    items_total_santim: int
    currency: str
    has_price_changes: bool
    can_check_out: bool
    zone_code: str | None
    # Every line is a digital item (D-115): checkout needs no address.
    is_digital: bool = False
    groups: list[CartGroupOut]


class CartCountOut(ApiModel):
    """How many items the cart holds: the quantities of its lines, added up."""

    items: int


class DeliveryChoiceIn(ApiModel):
    store_slug: StoreSlug
    method: DeliveryMethod


class ReadDeliveryIn(ApiModel):
    """What the buyer read of one shop's delivery on the review step (D-180)."""

    store_slug: StoreSlug
    fee_santim: Annotated[int, Field(ge=0)]
    promised_hours: int | None = None


PersonName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)]


class PickUpIn(ApiModel):
    """Who picks everything up at the shops (D-187): checked as a guest's name and number are."""

    recipient_name: PersonName
    phone: PhoneText


class QuoteIn(ApiModel):
    # Null for a cart of digital items (D-115), which goes to no address, and with `pick_up`.
    address_id: uuid.UUID | None = None
    # In the place of an address, when every shop's goods are picked up there (D-187).
    pick_up: PickUpIn | None = None
    # A digital item's way ("digital") may be left out: it is the only one.
    deliveries: Annotated[list[DeliveryChoiceIn], Field(max_length=30)]

    @model_validator(mode="after")
    def _an_address_or_who_picks_it_up(self) -> Self:
        if self.address_id is not None and self.pick_up is not None:
            raise ValueError("give an address, or who picks everything up, not both")
        return self


class CheckoutIn(QuoteIn):
    """There is no price in this request. The browser says what and where;
    the server decides what it costs."""

    payment_method: PaymentMethod
    # The grand total the buyer saw on the review step. Compared, never used.
    expected_total_santim: Annotated[int, Field(gt=0)]
    # The price and the time of each shop's delivery that the buyer read there. Compared, never used:
    # `delivery_changed` when one of them is not so any more. Null from a page that was opened
    # before MarkX sent them.
    read: Annotated[list[ReadDeliveryIn], Field(max_length=30)] | None = None
    # Made up by the client once per submission; a repeat returns the same order.
    idempotency_key: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{16,64}$")]


class GuestDetailsIn(ApiModel):
    """A guest's name, delivery address and phone number (C-07, D-108),
    checked as a saved address is. The number is NOT confirmed: it is used
    for the delivery and for the limits counted per number, never to find,
    open or join the account that has it.

    Without an area and a landmark (D-187) the guest picks everything up at the shops: then there is
    a name and a number, and nothing about a place."""

    recipient_name: PersonName
    phone: PhoneText
    phone2: PhoneText | None = None
    delivery_area_id: uuid.UUID | None = None
    # With "another place" of a region: the name of the town (D-180).
    place_name: PlaceName | None = None
    landmark: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]
        | None
    ) = None
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    driver_notes: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] | None
    ) = None

    @model_validator(mode="after")
    def _a_whole_place_or_none(self) -> Self:
        if (self.delivery_area_id is None) != (self.landmark is None):
            raise ValueError("an area and a landmark belong together")
        beside = (self.phone2, self.place_name, self.latitude, self.longitude, self.driver_notes)
        if self.delivery_area_id is None and any(one is not None for one in beside):
            raise ValueError("without an area there is only a name and a phone number")
        return self


class GuestQuoteIn(ApiModel):
    guest: GuestDetailsIn
    deliveries: Annotated[list[DeliveryChoiceIn], Field(max_length=30)]


class GuestCheckoutIn(GuestQuoteIn):
    """There is no price, and no way to pay in advance, in this request: a
    guest pays at the door only (C-07)."""

    payment_method: PaymentMethod
    # The grand total the guest saw on the review step. Compared, never used.
    expected_total_santim: Annotated[int, Field(gt=0)]
    # As in `CheckoutIn`.
    read: Annotated[list[ReadDeliveryIn], Field(max_length=30)] | None = None
    # Made up by the browser once per submission; a repeat from the same
    # browser returns the same order.
    idempotency_key: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{16,64}$")]
    # The one-time token of the bot check (Turnstile, action "guest_checkout").
    bot_token: str | None = Field(default=None, max_length=4096)


class GuestOrderAgainIn(ApiModel):
    """The key the order was placed with, which the tab has kept (D-128)."""

    idempotency_key: IdempotencyKey


class KeepOut(ApiModel):
    """Where the buyer without an account can keep this order, and where it is kept (D-167). Said
    to whoever has the order's own link."""

    open: bool = Field(description="Something can still happen with the order: it can be kept.")
    telegram_link: str | None = Field(
        default=None,
        description="Opens MarkX's bot, where “Start” keeps the order in that Telegram. Works for "
        "an hour. Null where this server has no bot.",
    )
    in_telegram: bool = Field(default=False, description="News of the order go to a Telegram.")
    email_offered: bool = False
    email_to: str | None = Field(
        default=None, description="Where the news go by email, all but a few letters hidden."
    )
    email_can_change: bool = Field(default=False, description="The address may still be corrected.")
    addresses_left: int = Field(
        default=0,
        description="To how many other email addresses this order can still go: three in all, "
        "corrected ones included (D-190). 1: the next one is the last.",
    )
    new_codes: int = Field(
        default=0,
        description="A link that went to a wrong address has ended: so often has a code for the door "
        "that this order shows now become a new one. 0: it is the first one.",
    )
    telegram_by_email: bool = Field(
        default=False,
        description="News of the order go to a Telegram that came from the link in an email: it ends "
        "with that link. The guest can still choose one that stays.",
    )
    phone_key: str | None = Field(
        default=None,
        description="News on the phone itself (D-203): what its browser needs to say yes. Null where "
        "that is switched off.",
    )
    on_a_phone: bool = Field(
        default=False, description="A phone said yes to news of the order, and still takes them."
    )
    on_this_phone: bool = Field(
        default=False,
        description="That phone is the one that asks. Said only where it gave its own address.",
    )


class KeepByEmailIn(ApiModel):
    email: str = Field(max_length=320)
    language: Literal["am", "en"]


class LostOrderIn(ApiModel):
    email: str = Field(max_length=320)
    language: Literal["am", "en"]
    bot_token: str | None = Field(default=None, max_length=4096)


class LostOrderWaysOut(ApiModel):
    """How a buyer without an account finds an order again (D-167)."""

    telegram_link: str | None = Field(
        description="MarkX's bot, which shows the orders kept in that Telegram."
    )
    email: bool = Field(description="MarkX can email the links of an address's open orders.")


class EndOrderEmailsIn(ApiModel):
    token: str = Field(max_length=200)
    again: bool = Field(default=False, description="Takes “no more emails” back.")


class EndOrderEmailsOut(ApiModel):
    emails: bool = Field(description="Whether emails about this order go to this address now.")
    can_undo: bool = Field(description="False after “This is not mine”.")


class GuestOrderOut(ApiModel):
    """All a guest gets (C-07, D-108): the order's code and its secure
    tracking link, the way back to the order. With it the guest may keep the
    order in Telegram or by email (D-167)."""

    order_code: str
    tracking_path: str
    tracking_expires_at: datetime


class AmountOut(ApiModel):
    quantity: int
    unit: UnitCode


class NumberIn(ApiModel):
    """The phone number of the order that is about to be placed (D-208); none before anything is typed
    (D-215)."""

    phone: PhoneText | None = None


class NumberLinkIn(NumberIn):
    again: bool = Field(
        default=False, description="The link of before did not work: a new one, and that one ends."
    )


class NumberLinkOut(ApiModel):
    # Opens the bot, which asks for the number with Telegram's own button.
    link: str
    expires_at: datetime


class NumberStandingOut(ApiModel):
    state: Literal["none", "waiting", "confirmed", "another_number"]
    # Of a number that was not typed here: how it ends (D-215).
    ending: str | None = None


class ConfirmWordsOut(ApiModel):
    """The words of the way to confirm a number in Telegram, as a refusal has them (`orders/limits.py`)."""

    phone: str | None
    button: str
    waiting: str
    asking: str
    confirmed: str
    confirmed_before: str
    another: str
    failed: str


class RoomOut(ApiModel):
    """What somebody may order, before anything is typed (D-215)."""

    # How the number ends that was confirmed in this browser.
    confirmed_ending: str | None
    # Null: as many as the shop has.
    pieces_of_product: int | None
    pieces_of_shop: int | None
    at_most_santim: int
    open_orders_at_most: int
    # Why what stands on the page is more than that, and what to do; empty: it is not.
    words: list[str]
    confirm: ConfirmWordsOut | None
    # Which number has to stand in the order, where one is confirmed.
    confirmed: str | None


class GuestCheckoutTermsOut(ApiModel):
    """What the guest checkout offers today (C-07, AD-13; D-108)."""

    enabled: bool
    # A guest pays at the door, for orders up to this total.
    max_order_value_santim: int
    # Whether a guest may collect at the shop instead of a delivery.
    shop_collection: bool


class QuoteItemOut(ApiModel):
    """One line of the order as it was priced (D-124): the review lists these,
    so that it never names other goods than the ones its total is for."""

    offer_id: uuid.UUID
    product_name: str
    variant_label: str
    quantity: int
    unit: UnitCode
    made_to_order_days: int | None
    # What the buyer asks the shop for with an item made to order (D-114).
    note: str | None


class QuoteGroupOut(ApiModel):
    store_slug: str
    store_name: str
    seller_legal_name: str
    shop_address: str
    return_policy: str
    opening: OpeningOut | None = None
    delivery_method: str
    delivery_fee_santim: int
    promised_hours: int | None
    # It comes from another town (D-180), and from which.
    to_other_town: bool = False
    town_name_am: str
    town_name_en: str
    items: list[QuoteItemOut]
    items_total_santim: int
    total_santim: int


class OrderNoticeOut(ApiModel):
    """The notice the buyer reads before placing the order (C-27, D-110)."""

    version: str
    # True while the words are the engineering draft, not the founder's own.
    provisional: bool
    title: str
    points: list[str]


class QuoteOut(ApiModel):
    items_total_santim: int
    delivery_total_santim: int
    grand_total_santim: int
    currency: str
    # Null for a digital order (D-115), and where everything is picked up (D-187): it goes to no
    # address.
    zone_code: str | None
    is_digital: bool = False
    # False when something comes by bus or another transport: that is paid by phone (D-180).
    cash_possible: bool = True
    price_changes: list[dict[str, Any]]
    groups: list[QuoteGroupOut]
    # Shown right above "Place order", in the language asked for (C-27).
    notice: OrderNoticeOut


class SizeThereOut(ApiModel):
    """One size or colour in which a product is sold now (D-209)."""

    offer_id: uuid.UUID
    label: str
    available: int = Field(description="For a buyer at most 5.")


class OrderItemOut(ApiModel):
    id: uuid.UUID
    offer_id: uuid.UUID
    title: str
    # The product's first photo today, or null (D-113).
    thumb_url: str | None
    variant_label: str
    condition: str
    warranty_months: int
    unit_price_santim: int
    quantity: int
    # As it was sold when the order was placed (D-215).
    unit: UnitCode
    line_total_santim: int
    # Made to order (D-114): the days the shop said it needs, and what the
    # buyer asked for, both as they were when the order was placed.
    made_to_order_days: int | None = None
    buyer_note: str | None = None
    # A digital item (D-115): how it reaches the buyer, and when the shop's
    # recorded payment released it.
    digital_delivery: DigitalKind | None = None
    digital_released_at: datetime | None = None
    # Only on the signed-in buyer's own order page, and only while the item
    # may be used (released, the part delivered, completed or under a
    # problem report, the listing not taken down by staff): the licence key,
    # or whether a download link can be asked for, with the file's name and
    # size. Never on the tracking link, a shop's page or staff's.
    digital_key: str | None = None
    can_download: bool = False
    digital_file_name: str | None = None
    digital_size_bytes: int | None = None
    # Once it is delivered, of a product in several sizes (D-209): which are there instead.
    sizes: list[SizeThereOut] = Field(default_factory=list)


class DownloadLinkOut(ApiModel):
    """A download link for one released digital item (D-115): it works only
    for the signed-in buyer it was made for, and only until it expires."""

    url: str
    expires_at: datetime


class StatusEventOut(ApiModel):
    from_status: str | None
    to_status: str
    actor_type: str
    reason: str | None
    occurred_at: datetime
    # With whom the parcel went out that time (D-164): for the shop and for staff only.
    rider_name: str | None = None
    rider_phone: str | None = None


class SellerContactOut(ApiModel):
    phone: str
    shop_address: str


class TrackingEventOut(ApiModel):
    status: str
    note: str | None
    source: str
    occurred_at: datetime


class ShipmentOut(ApiModel):
    """The delivery of one seller order (J.10). The handover code is never here."""

    status: str
    method: str
    promised_hours: int | None
    rider_name: str | None
    # Shown to the buyer only once the parcel is on its way.
    rider_phone: str | None
    # To another town than the shop's (D-180). By bus or another transport: with whom, and the number
    # to call; and on which day it should arrive.
    to_other_town: bool = False
    courier_name: str | None = None
    courier_phone: str | None = None
    arrives_on: date | None = None
    dispatched_at: datetime | None
    delivered_at: datetime | None
    failure_reason: str | None
    events: list[TrackingEventOut]


class ProblemMessageOut(ApiModel):
    author_type: str
    body: str
    created_at: datetime


class ProblemGoodsOut(ApiModel):
    """A line of the order that is wrong (D-176)."""

    order_item_id: uuid.UUID
    quantity: int


class InsteadOut(ApiModel):
    """A line that is wrong, of a product in several sizes (D-209)."""

    order_item_id: uuid.UUID
    # Another size in its place: the one that would fit, and once the shop has offered another piece the
    # one that comes. Empty: the same goods.
    other_offer_id: uuid.UUID | None = None
    other_label: str = ""
    # For the shop and for staff: in which sizes the product is sold now.
    sizes: list[SizeThereOut] = Field(default_factory=list)


class ProblemOfferOut(ApiModel):
    """What the shop answered, or what staff decided: how the problem ends (D-176)."""

    number: int = Field(description="A yes or no is to the offer with this number.")
    way: Literal["another_piece", "part_back", "all_back", "none"]
    # How much the buyer gets back: a part, or all of it with the delivery.
    amount_santim: int | None
    goods_back: bool
    reason: str | None
    offered_at: datetime | None


class ProblemOut(ApiModel):
    """A problem the buyer reported on a delivered part (D.17), and how shop and buyer settle it, or
    staff decide (D-176)."""

    stage: Literal["shop", "buyer", "doing", "check", "staff", "done"] = Field(
        description="Who has to act: the shop answers; the buyer says yes or no; the shop does what "
        "was agreed; the buyer says whether it is there; MarkX's staff; nobody any more."
    )
    wish: Literal["another_piece", "part_back", "all_back", "unknown"]
    goods: list[ProblemGoodsOut]
    instead: list[InsteadOut] = Field(default_factory=list)
    answer_due_at: datetime | None
    offer: ProblemOfferOut | None
    shop_answer: ProblemOfferOut | None = Field(
        default=None, description="What the shop had answered, once staff decided."
    )
    settled_by: Literal["both", "staff"] | None
    settled_at: datetime | None
    do_by: datetime | None
    said_done_at: datetime | None
    silent_at: datetime | None = Field(
        default=None,
        description="When it goes on without the buyer's word: an offer goes to staff, and what the "
        "shop has done counts as done.",
    )
    done_by: Literal["buyer", "time", "staff"] | None
    staff_why: (
        Literal[
            "kind",
            "no_answer",
            "disagrees",
            "buyer_no",
            "buyer_silent",
            "not_done",
            "buyer_says_not",
        ]
        | None
    )
    # For the shop: whether another piece is left, and whether it still has to say which of the goods
    # that came back are good.
    piece_left: bool | None = None
    goods_to_look_at: bool = False
    problem_type: str
    description: str
    status: str
    opened_at: datetime
    decision_due_at: datetime
    decision: str | None
    decision_reason: str | None
    resolved_at: datetime | None
    messages: list[ProblemMessageOut]


class PayToOut(ApiModel):
    """Where the buyer of a digital product pays the shop (D-132)."""

    kind: Literal["telebirr", "bank"]
    bank_name: str | None
    account_name: str
    # Only on the signed-in buyer's own order page.
    account_number: str | None
    account_last4: str


class PaymentClaimOut(ApiModel):
    """The buyer said "I have paid" (D-132). Their word, never a record."""

    id: uuid.UUID
    method: str
    reference: str
    claimed_at: datetime
    answer: Literal["not_received"] | None
    answered_at: datetime | None


class DigitalPaymentOut(ApiModel):
    """How an accepted digital part is being paid (D-132)."""

    # Null for a part accepted before shops wrote where buyers pay.
    pay_to: PayToOut | None
    claims: list[PaymentClaimOut]
    can_claim: bool
    # The shop may answer "I have not received it".
    can_answer: bool
    can_report_problem: bool
    # From when a problem may be reported, once "I have paid" was said.
    problem_opens_at: datetime | None
    problem_reported_at: datetime | None
    # The buyer's words to MarkX: never in what the shop is sent.
    problem_text: str | None
    # MarkX staff have looked at the report, or have ended the order (D-135).
    looked_at: datetime | None = None
    ended_by_staff: bool = False
    # ... and both sides can still answer the reason (D-137).
    can_answer_staff: bool = False
    answer_staff_days: int = 0
    # Why the buyer should not pay to `pay_to` now: MarkX has suspended the
    # shop, or the shop has written another place since.
    hold_back: Literal["shop_suspended", "changed_since"] | None = None
    # The shop may end the order: the buyer did not come back.
    can_end: bool = False
    end_opens_at: datetime | None = None


class ReceivedOut(ApiModel):
    """ "Did you get this order?" (D-134): why it was asked, the buyer's word,
    and what staff decided beside what the shop said."""

    cause: Literal["failed", "returned", "not_marked", "on_the_road"]
    asked_at: datetime
    answer_until: datetime
    can_answer: bool
    answer: Literal["yes", "no"] | None
    answered_at: datetime | None
    waits_for_staff: bool
    decision: Literal["delivered", "not_delivered"] | None
    decision_reason: str | None
    decided_at: datetime | None
    # Whether it was the rider who said that the delivery did not work (D-164).
    by_rider: bool = False


class OrderMessageOut(ApiModel):
    author_type: Literal["buyer", "seller", "staff"]
    body: str
    created_at: datetime


class ConversationOut(ApiModel):
    """What staff, the buyer and the shop write about a part that waits for
    staff (D-134). All three read all of it."""

    # Staff may write; the two sides may answer once staff have written.
    open: bool
    messages: list[OrderMessageOut]


class ReceivedAnswerIn(ApiModel):
    got_it: bool


class WithoutSaleOut(ApiModel):
    accepted: int
    without_sale: int
    returned: int
    not_marked: int
    share: float | None


class ShopWithoutSaleOut(WithoutSaleOut):
    seller_id: uuid.UUID
    trade_name: str


class WithoutSaleListOut(ApiModel):
    """Accepted orders of the last days that ended without a sale (D-134): for
    every shop, the most first, and for all of them together."""

    days: int
    all_shops: WithoutSaleOut
    shops: list[ShopWithoutSaleOut]


class ConfirmByPhoneIn(ApiModel):
    """Staff called a buyer who cannot show the code (D-183)."""

    # Whom they reached, and at which number: one of the order's, or another one.
    reached: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    phone: Annotated[
        str, StringConstraints(strip_whitespace=True, pattern=r"^\+?[0-9][0-9 ]{2,19}$")
    ]
    password: Annotated[str, StringConstraints(min_length=1, max_length=256)]


class ByPhoneOut(ApiModel):
    """For staff: whether the buyer may confirm this part by phone now, and what was written down
    when they did (D-183)."""

    possible: bool
    reached: str | None = None
    phone: str | None = None
    confirmed_at: datetime | None = None


class PickUpOut(ApiModel):
    """Where the buyer picks the goods up, and when the shop is open (D-182)."""

    address: str
    latitude: float | None
    longitude: float | None
    town_name_am: str
    town_name_en: str
    # Whether it is open now; null for a shop that has not said its hours.
    opening: OpeningOut | None
    # Seven days, Monday first; null as above, and then the shop's own words about them.
    week: WeekHours | None
    working_hours: str


class BuyerSellerOrderOut(ApiModel):
    id: uuid.UUID
    store_slug: str
    store_name: str
    status: str
    items_total_santim: int
    delivery_fee_santim: int
    total_santim: int
    response_deadline: datetime
    # While it waits for an answer: whether the shop is open, and when it is (D-171).
    opening: OpeningOut | None = None
    confirmed_at: datetime | None
    # The day the shop said an item made to order will be ready (D-114).
    ready_by: date | None = None
    closed_reason: str | None
    delivery_method: str
    promised_hours: int | None
    payment_method: str | None
    payment_reference: str
    ready_at: datetime | None
    delivered_at: datetime | None
    completed_at: datetime | None
    problem_window_ends_at: datetime | None
    paid_method: str | None
    paid_at: datetime | None
    # What the shop gave back when a problem ended with it (D-176).
    given_back_santim: int = 0
    can_cancel: bool
    # The last whole day on which an accepted order is kept: then MarkX cancels it (D-184).
    last_day: date | None = None
    # Accepted, not sent, and the time that was promised is over.
    is_late: bool = False
    can_confirm_received: bool
    # "Report a problem" is open: delivered, and inside the problem window.
    can_report_problem: bool
    problem: ProblemOut | None
    # An accepted digital part (D-132): never on the tracking link.
    digital_payment: DigitalPaymentOut | None = None
    # Goods that came by bus or another transport (D-180), from when they are on their way until they
    # are paid: where the buyer pays the shop once they have looked at them. Null when the shop has
    # not written it: then the buyer asks on the phone. Never on a signed-in buyer's tracking link.
    pay_to: PayToOut | None = None
    # Where the shop stands (D-180).
    town_name_am: str = ""
    town_name_en: str = ""
    # Goods that the buyer picks up, from the acceptance until the handover (D-182).
    pick_up: PickUpOut | None = None
    # On the staff's page alone (D-183).
    by_phone: ByPhoneOut | None = None
    # Not on a signed-in buyer's tracking link (D-134).
    received: ReceivedOut | None = None
    conversation: ConversationOut | None = None
    # The one-time code (C-15), shown only while a handover is awaited, to
    # the signed-in buyer and, on a guest's order, on its tracking page
    # (D-108). Give it only after seeing the goods.
    handover_code: str | None
    shipment: ShipmentOut
    # Null until the seller confirms (blueprint C.5).
    seller_contact: SellerContactOut | None
    items: list[OrderItemOut]
    events: list[StatusEventOut]


class OrderOut(ApiModel):
    id: uuid.UUID
    code: str
    # Derived from the seller orders on every read; never stored.
    status: str
    created_at: datetime
    # The secure link to this page without sign-in (D.14); only on the buyer's own view.
    tracking_path: str | None
    # Placed by a guest (C-07, D-108): no account, and a phone number nobody
    # confirmed. Never on a shop's view of the order.
    is_guest: bool
    payment_mode: str
    currency: str
    items_total_santim: int
    delivery_total_santim: int
    grand_total_santim: int
    address: dict[str, Any]
    # Every line is a digital item (D-115): no address, nothing carried.
    is_digital: bool = False
    seller_orders: list[BuyerSellerOrderOut]


class OrderCountOut(ApiModel):
    """The number on "To receive" of the account page (D-124)."""

    to_receive: int


class AlternativeOfferOut(RankedOfferOut):
    product_slug: str


class AlternativeOut(ApiModel):
    """The next-best offer for one line of a part that fell through (C-26)."""

    order_item_id: uuid.UUID
    quantity: int
    offer: AlternativeOfferOut


LongText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=2000)]


Wish = Literal["another_piece", "part_back", "all_back", "unknown"]


# The offer of the size that takes the place of a line, by its `order_item_id` (D-209).
Sizes = Annotated[dict[uuid.UUID, uuid.UUID], Field(max_length=30)]


class ProblemIn(ApiModel):
    problem_type: Literal[
        "not_received", "wrong_item", "not_as_described", "damaged", "suspected_fake", "other",
        # Of goods, and of digital items (D-176).
        "does_not_fit", "file_does_not_open", "key_does_not_work",
    ]  # fmt: skip
    description: LongText
    wish: Wish = "unknown"
    goods: dict[uuid.UUID, Annotated[int, Field(ge=1, le=1000)]] | None = Field(
        default=None, max_length=30,
        description="Which goods are wrong: how many of each `order_item_id`. Left out: all of them.",
    )  # fmt: skip
    sizes: Sizes | None = Field(
        default=None, description="The size that would fit, of a product in several (D-209)."
    )


class ProblemAnswerIn(ApiModel):
    """The buyer's yes or no to what the shop offers (D-176)."""

    yes: bool
    offer_number: int = Field(ge=1, description="The offer that was read.")
    words: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] | None = None


class ProblemDoneIn(ApiModel):
    """Whether the money, or the other piece, is there (D-176)."""

    yes: bool


class ShopAnswerIn(ApiModel):
    """How the shop would end a problem (D-176)."""

    way: Literal["another_piece", "part_back", "all_back", "none"]
    amount_santim: int | None = Field(default=None, gt=0, description="With `part_back`.")
    goods_back: bool = Field(default=False, description="With `all_back`: the goods come back.")
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = Field(
        default=None, description="The buyer reads it. With `none` it is needed."
    )
    sizes: Sizes | None = Field(
        default=None, description="With `another_piece`: another size in the place of a line."
    )


class ShopDoneIn(ApiModel):
    """ "I have paid it back", or "the other piece is there" (D-176)."""

    digital_keys: dict[uuid.UUID, DigitalKey] = Field(
        default_factory=dict, max_length=30, description="The new key of each line that had one."
    )


class GoodsGoodIn(ApiModel):
    """Which of the goods that came back are good to sell again (D-176)."""

    order_item_ids: list[uuid.UUID] = Field(max_length=30)


class ProblemMessageIn(ApiModel):
    body: LongText
    # The same message sent again after a lost connection arrives once (D-128).
    idempotency_key: IdempotencyKey | None = None


class DecideReceivedIn(ApiModel):
    delivered: bool
    reason: Reason


class ResolveProblemIn(ApiModel):
    decision: Literal["no_action", "seller_refunded", "part_back", "another_piece"]
    reason: Reason
    # With a refund: the goods go back to the shop, which says then whether they are good to sell.
    goods_returned: bool = False
    amount_santim: int | None = Field(default=None, gt=0, description="With `part_back`.")
    happened: bool = Field(
        default=True,
        description="It has happened, and the order ends. Otherwise the shop does it now, and the "
        "buyer says whether it is there (D-176).",
    )
    sizes: Sizes | None = Field(
        default=None, description="With `another_piece`: another size in the place of a line."
    )


class DeskOrderOut(ApiModel):
    """One shop's part of an order in the staff's list (D-165). Nothing about the buyer."""

    seller_order_id: uuid.UUID
    order_code: str
    placed_at: datetime
    store_name: str
    shop_phone: str
    pieces: int
    # The same for each kind of it, where not all is sold by the piece (D-215).
    amounts: list[AmountOut]
    total_santim: int
    # Of these, the delivery (D-180): the goods cost the rest.
    delivery_fee_santim: int
    status: str
    delivery_method: str
    since: datetime = Field(description="When it came to where it stands.")
    reason: (
        Literal["unanswered", "failed", "on_the_road", "not_sent", "not_picked_up", "not_paid"]
        | None
    ) = Field(description="Why it needs somebody; null when it does not.")
    buyer_got_it: bool = Field(
        default=False,
        description="The buyer has said that they got it: staff have to decide, not the shop.",
    )
    answer_until: datetime | None
    handed_over_at: datetime | None
    accepted_at: datetime | None


class DeskOrdersOut(ApiModel):
    need_somebody: int
    more: bool
    orders: list[DeskOrderOut]


class OpenProblemOut(ApiModel):
    seller_order_id: uuid.UUID
    order_code: str
    store_slug: str
    problem_type: str
    status: str
    opened_at: datetime
    decision_due_at: datetime
    # Where it stands, and why it is with staff (D-176); null for the other two kinds.
    stage: str | None = None
    staff_why: str | None = None
    act_by: datetime | None = Field(
        default=None, description="Until when the shop has to answer, or to do what was settled."
    )
    # Staff have looked at it and wait for the shop or the buyer (D-135).
    looked_at: datetime | None = None
    # Of one shop's list (D-189): its name, how a problem ended and when, and what was given back.
    store_name: str | None = None
    decision: Literal["no_action", "seller_refunded", "part_back", "another_piece"] | None = None
    ended_at: datetime | None = None
    given_back_santim: int = 0


class CancelIn(ApiModel):
    reason: Reason | None = None


class DeclineIn(ApiModel):
    reason: Reason


class ConfirmIn(ApiModel):
    # Required when the part has an item made to order (D-114): the day it
    # will be ready, Addis Ababa time.
    ready_by: date | None = None


class DispatchIn(ApiModel):
    rider_name: ShortText | None = None
    rider_phone: PhoneText | None = None
    # By bus or another transport (D-180): with whom, and a number to call.
    courier_name: ShortText | None = None
    courier_phone: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] | None = None  # fmt: skip
    # To another town, and by transport: the day on which it should arrive, Addis Ababa time.
    arrives_on: date | None = None


class HandoverIn(ApiModel):
    code: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9]{6}$")]


class PaymentRecordIn(ApiModel):
    method: PaymentMethod
    # A digital order (D-115): the licence key or code for each line that
    # sells one, by order line id. Recording the payment releases the items.
    digital_keys: dict[uuid.UUID, DigitalKey] = Field(default_factory=dict, max_length=30)


class PaymentClaimIn(ApiModel):
    """ "I have paid": how, and the payment's reference (D-132)."""

    method: Literal["telebirr", "bank_transfer", "ethqr"]
    reference: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class NotReceivedIn(ApiModel):
    """The shop answers one "I have paid": the one it has read (D-132)."""

    claim_id: uuid.UUID


class PaymentProblemIn(ApiModel):
    description: LongText


class ReasonIn(ApiModel):
    reason: Reason


class DeliveryAreaOut(ApiModel):
    zone_code: str | None
    zone_name_am: str | None
    zone_name_en: str | None
    area_name_am: str | None
    area_name_en: str | None
    # Of an order since D-180: the town and its region. In a town whose areas have no names of their
    # own the area is the town.
    town_name_am: str | None = None
    town_name_en: str | None = None
    region_name_am: str | None = None
    region_name_en: str | None = None
    town_has_areas: bool = True


class BuyerContactOut(ApiModel):
    recipient_name: str | None
    phone: str | None
    phone2: str | None
    landmark: str | None
    latitude: float | None
    longitude: float | None
    driver_notes: str | None


class SellerOrderOut(ApiModel):
    """One seller's part of an order. Nothing here belongs to another seller."""

    id: uuid.UUID
    order_code: str
    status: str
    placed_at: datetime
    response_deadline: datetime
    confirmed_at: datetime | None
    # The day the shop said an item made to order will be ready (D-114).
    ready_by: date | None = None
    # Confirming this part needs `ready_by`: it has an item made to order.
    needs_ready_by: bool = False
    closed_reason: str | None
    items_total_santim: int
    delivery_fee_santim: int
    total_santim: int
    estimated_fee_santim: int
    # The fee actually charged, once the order completed (D.19).
    fee_santim: int | None
    # D-116: the rate (basis points; 300 is 3%) and cap per order copied onto
    # the lines when the order was placed, and where the fee stands:
    # `estimate` before completion, `charged`, `reversed` (taken back by
    # staff), or `none` for an order that ended without the sale standing.
    fee_rate_bps: int = 0
    fee_cap_santim: int | None = None
    fee_status: Literal["estimate", "charged", "reversed", "none"] = "estimate"
    # D-117 (F-34): set while the shop is in its free founding months (the
    # estimate is then 0) or when the sale completed in them (charged 0): the
    # moment those months end. `fee_after_free_santim` is the fee if the sale
    # completes after that moment, from the rate copied at placement.
    fee_free_until: datetime | None = None
    fee_after_free_santim: int | None = None
    # As on the buyer's page (D-184).
    last_day: date | None = None
    is_late: bool = False
    delivery_method: str
    promised_hours: int | None
    payment_method: str | None
    payment_reference: str
    ready_at: datetime | None
    delivered_at: datetime | None
    completed_at: datetime | None
    problem_window_ends_at: datetime | None
    paid_method: str | None
    paid_at: datetime | None
    # What the shop gave back when a problem ended with it (D-176).
    given_back_santim: int = 0
    handover_attempts_left: int
    # A gate photo to show (C-08; D-107): only while this shop delivers the
    # order to the door, and only to the roles that see buyers' contacts.
    has_gate_photo: bool = False
    problem: ProblemOut | None
    # An accepted digital part: what the buyer said of paying (D-132).
    digital_payment: DigitalPaymentOut | None = None
    received: ReceivedOut | None = None
    conversation: ConversationOut | None = None
    # A digital part waits for the shop's answer, and the shop's owner has
    # not written where buyers pay: it cannot be accepted yet (D-132).
    where_to_pay_missing: bool = False
    shipment: ShipmentOut
    delivery_area: DeliveryAreaOut
    # Nobody has confirmed the phone number on this order, and the shop can still call before it packs
    # or sends (D-208).
    number_unconfirmed: bool = False
    # Null until this seller confirms (blueprint C.5).
    buyer: BuyerContactOut | None
    items: list[OrderItemOut]
    events: list[StatusEventOut]
