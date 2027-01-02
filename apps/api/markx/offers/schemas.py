from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal, Self

from pydantic import AfterValidator, Field, StringConstraints, model_validator

from markx.catalog.units import UnitCode
from markx.core.schemas import ApiModel
from markx.offers.digital import LINK_MAX_CHARS
from markx.offers.models import MOST_OF_A_LINE
from markx.offers.service import MADE_TO_ORDER_MAX_DAYS, MAX_PRICE_SANTIM, MAX_STOCK
from markx.sellers.opening_schemas import OpeningOut

# A digital item (D-115): how it reaches the buyer.
DigitalKind = Literal["file", "key", "link"]
DigitalLink = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=12, max_length=LINK_MAX_CHARS)
]

PriceSantim = Annotated[int, Field(gt=0, le=MAX_PRICE_SANTIM)]
Quantity = Annotated[int, Field(ge=0, le=MAX_STOCK)]
WarrantyMonths = Annotated[int, Field(ge=0, le=120)]
WarrantyNote = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]
ConditionText = Literal["new", "open_box", "refurbished", "used"]
Threshold = Annotated[int, Field(ge=0, le=10_000)]
# How many of a product one order may take at most, all its sizes together (D-215); null: as many as there are.
MostPerOrder = Annotated[int, Field(ge=1, le=MOST_OF_A_LINE)]


class OfferIn(ApiModel):
    variant_id: uuid.UUID
    condition: ConditionText = "new"
    price_santim: PriceSantim
    quantity: Quantity
    warranty_months: WarrantyMonths = 0
    warranty_note: WarrantyNote | None = None
    # A product goes where its shop sends, unless the shop says otherwise for it (D-182).
    delivers_by_seller_rider: bool = True
    delivers_by_partner_courier: bool = False
    offers_shop_collection: bool = True
    # Brought to nobody in another town, whatever the shop says of its other goods (D-180).
    own_town_only: bool = False
    low_stock_threshold: Threshold = 2
    most_per_order: MostPerOrder | None = None


class OfferUpdateIn(ApiModel):
    price_santim: PriceSantim | None = None
    warranty_months: WarrantyMonths | None = None
    warranty_note: WarrantyNote | None = None
    delivers_by_seller_rider: bool | None = None
    delivers_by_partner_courier: bool | None = None
    offers_shop_collection: bool | None = None
    own_town_only: bool | None = None
    # Null takes the limit away; left out, it stays as it is.
    most_per_order: MostPerOrder | None = None


class StockIn(ApiModel):
    on_hand: Quantity
    low_stock_threshold: Threshold | None = None


class CheckInIn(ApiModel):
    # Omit to confirm every live offer.
    offer_ids: Annotated[list[uuid.UUID], Field(max_length=500)] | None = None


class CheckInOut(ApiModel):
    confirmed: int


class SellerChoiceOut(ApiModel):
    """One size or colour of a shop's own product, as its shop sees it (D-209)."""

    offer_id: uuid.UUID
    words: list[str]
    kept: list[str] = Field(
        default_factory=list,
        description="The same words as they are kept: a common colour by its code.",
    )
    label: str
    price_santim: int
    own_price: bool = Field(description="It keeps its price when the price of all changes.")
    on_hand: int
    reserved: int
    available: int
    on_the_way: int


class SellerOfferOut(ApiModel):
    id: uuid.UUID
    variant_id: uuid.UUID
    product_id: uuid.UUID
    product_slug: str
    product_name: str
    # The product's first ready photo, as on its card (D-124).
    thumb_url: str | None
    variant_attributes: dict[str, Any]
    variant_label: str
    model_code: str | None
    condition: str
    price_santim: int
    # What the price is for: a piece, a kilo and so on (D-215).
    unit: UnitCode
    most_per_order: int | None
    currency: str
    warranty_months: int
    warranty_note: str | None
    delivers_by_seller_rider: bool
    delivers_by_partner_courier: bool
    offers_shop_collection: bool
    own_town_only: bool = False
    status: str
    on_hand: int = Field(
        description="What is in the shop now: kept for orders and free to sell together, and nothing "
        "that is on its way or handed over (D-185)."
    )
    reserved: int = Field(description="What of it is kept for orders.")
    available: int = Field(description="What of it is free to sell.")
    on_the_way: int = Field(
        default=0, description="Beside these: with a rider or a bus, or not taken in again yet."
    )
    low_stock_threshold: int
    is_low_stock: bool
    choices: list[SellerChoiceOut] = Field(
        default_factory=list,
        description="Its sizes or colours; the counts above are those of all together.",
    )
    # Days the shop needs to make it, or null when it is sold from stock (D-114).
    made_to_order_days: int | None = None
    # A digital item (D-115): "file", "key" or "link"; null for anything carried.
    digital_delivery: DigitalKind | None = None
    # A shop's own listing (D-114): its words and photos are changed on the
    # listing's own page.
    is_own_listing: bool = False
    needs_confirmation: bool
    price_confirmed_at: datetime
    stock_confirmed_at: datetime
    created_at: datetime


class PriceChangeOut(ApiModel):
    old_price_santim: int | None
    new_price_santim: int
    changed_at: datetime


class MovementOut(ApiModel):
    """A line of MarkX's own book, in which a piece stays until its order is over (`offers/shelf.py`).
    What is free to sell after it is `on_hand_after - reserved_after`."""

    delta_on_hand: int
    delta_reserved: int
    on_hand_after: int
    reserved_after: int
    reason: str
    created_at: datetime


class SellerOfferDetailOut(SellerOfferOut):
    price_history: list[PriceChangeOut]
    movements: list[MovementOut]


class DashboardOut(ApiModel):
    active_offers: int
    paused_offers: int
    stale_offers: int
    low_stock_offers: int
    prices_to_confirm: int


class PublicOfferOut(ApiModel):
    id: uuid.UUID
    variant_id: uuid.UUID
    condition: str
    price_santim: int
    unit: UnitCode
    # How many the shop gives in one order at most (D-215); null: as many as it has.
    most_per_order: int | None
    currency: str
    warranty_months: int
    warranty_note: str | None
    in_stock: bool
    # Capped: buyers learn "5 or more", not the seller's exact count.
    available: int
    # Made to order (D-114): the days the shop needs to make it after
    # confirming; null when it is sold from stock.
    made_to_order_days: int | None = None
    # A digital item (D-115): how it reaches the buyer, released on MarkX
    # when the shop records the payment; null for anything carried.
    digital_delivery: DigitalKind | None = None
    store_slug: str
    store_name: str
    seller_verification_level: int
    # Where the shop stands (D-180).
    town_code: str
    town_name_am: str
    town_name_en: str
    # Whether this product is brought to somebody in the shop's own town, and in other ones; and
    # whether it can be fetched at the shop. The price and the days are known for a place.
    brought_in_own_town: bool
    sent_to_other_towns: bool
    offers_shop_collection: bool
    price_confirmed_at: datetime
    # When the shop answers, if it has said its hours; and whether it takes orders now: not while
    # it is away (D-171).
    opening: OpeningOut | None = None
    takes_orders: bool = True
    # Where the buyer's place is known: the cheapest way there, and whether the shop stands in the
    # same town, so that the goods can be fetched (D-180).
    delivery_fee_santim: int | None = None
    delivery_method: str | None = None
    delivery_promised_hours: int | None = None
    in_the_same_town: bool = False


class RankedOfferOut(PublicOfferOut):
    total_santim: int
    price_is_fresh: bool
    is_default: bool
    default_reason: str | None
    # The shop's own stars, as on its page (D-179); null with no review.
    store_rating_average: float | None = None
    store_rating_count: int = 0


class ProductOffersOut(ApiModel):
    product_slug: str
    zone_code: str | None
    # What that place is called (D-180).
    zone_name_am: str | None = None
    zone_name_en: str | None = None
    offer_count: int
    lowest_price_santim: int | None
    offers: list[RankedOfferOut]
    only_on_the_site: bool = Field(
        default=False,
        description="A digital product, asked for inside Telegram or in the app, where none is sold.",
    )


class PriceStepOut(ApiModel):
    """From this day (Addis Ababa time), the lowest price was this."""

    day: date
    price_santim: int


class PriceSeriesOut(ApiModel):
    condition: str
    # How many of today's offers in this condition the line is drawn from.
    offers: int
    current_santim: int
    lowest_santim: int
    highest_santim: int
    steps: list[PriceStepOut]


class PriceHistoryOut(ApiModel):
    """The price-history chart of one version (C-21): for each condition,
    the lowest price day by day, from the price changes recorded."""

    product_slug: str
    variant_id: uuid.UUID | None
    # What every price in it is for.
    unit: UnitCode
    days: int
    from_day: date
    to_day: date
    series: list[PriceSeriesOut]


class PriceListItemOut(PublicOfferOut):
    product_slug: str
    product_name: str
    variant_attributes: dict[str, Any]
    variant_label: str
    # In several sizes or colours (D-209) the price is the lowest of what is there; whether others
    # cost more; and which there are, as one line.
    prices_differ: bool = False
    comes_in: str = ""
    # The product's first photo (D-113).
    thumb_url: str | None
    # As on the product's card everywhere else (D-123): whether the price was
    # confirmed lately (`offers.sink_after_days`), and the product's rating
    # to two places, null with no review.
    price_is_fresh: bool
    rating_average: float | None
    rating_count: int


class ModerationIn(ApiModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]


class OfferStatusOut(ApiModel):
    id: uuid.UUID
    seller_id: uuid.UUID
    status: str


class PriceListGroupOut(ApiModel):
    """A category of which something can be ordered now, and how many products."""

    slug: str
    name: str
    count: int


class PriceListLeftOutOut(ApiModel):
    """A product of the shop that is not in the list, and why, in words for the shop."""

    offer_id: uuid.UUID
    product_id: uuid.UUID
    name: str
    # What tells it apart: its version, that it is used.
    details: str
    reason: str
    words: str
    is_own_listing: bool
    # With this `before` the shop's list of offers begins with this one.
    offers_before: uuid.UUID


class ShopPriceListOut(ApiModel):
    """The price list for the shop's own channel (S-10, D-188), as the bot sends it too: the text
    of one Telegram message, or why there is none now."""

    text: str | None
    # So many products stand in it, and so many more did not fit.
    shown: int
    more: int
    # Of these, so many stand in no list of one category either.
    never: int
    reason: str | None
    words: str | None
    groups: list[PriceListGroupOut]
    left_out: list[PriceListLeftOutOut]
    # The bot's name, when this person's Telegram is connected: there the names are links.
    bot: str | None
    # The same list for Telegram, with a link at its end that opens the shop inside Telegram (D-202).
    # Empty while the bot is not prepared for it.
    text_for_telegram: str | None = None
    digital_not_in_telegram: bool = Field(
        default=False,
        description="What is digital stands in `text` and not in `text_for_telegram`: it is sold on "
        "the site alone.",
    )


class HeldOfferOut(ApiModel):
    """An offer staff took down and have not released (D-032)."""

    id: uuid.UUID
    seller_id: uuid.UUID
    store_slug: str
    store_name: str
    product_slug: str
    product_name: str
    variant_label: str
    condition: str
    price_santim: int
    unit: UnitCode
    status: str
    removed_by_staff_at: datetime
    reason: str | None


# -- a shop's own listing (D-114) ------------------------------------------------


def _a_title_or_none(title: str) -> str:
    if len(title) == 1:
        raise ValueError("a title has two letters at least")
    return title


# Empty: the shop has no words in that language, and buyers read the other's (D-147).
ListingTitle = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=200),
    AfterValidator(_a_title_or_none),
]
ListingDescription = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)]
MadeToOrderDays = Annotated[int, Field(ge=1, le=MADE_TO_ORDER_MAX_DAYS)]


ChoiceWord = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=24)]


class DiffersIn(ApiModel):
    """What the choices of a product differ in (D-209): its size, its colour, or a word of the shop's
    own, such as "Litres"."""

    kind: Literal["size", "colour", "own"]
    name: ChoiceWord | None = None


class ChoiceIn(ApiModel):
    """One size or colour: a word for each of `differs_in`, in their order."""

    words: Annotated[list[ChoiceWord], Field(min_length=1, max_length=2)]
    # How many are in the shop. Null: made to order, or as many as before.
    quantity: Quantity | None = None
    # A price of its own; null: the price of all.
    price_santim: PriceSantim | None = None


DiffersInList = Annotated[list[DiffersIn], Field(max_length=2)]
# Sixty are the most (P-209-1), and the service says it in words of its own (`choices_too_many`); this is only
# so that nobody sends a million.
ChoiceList = Annotated[list[ChoiceIn], Field(max_length=1_000)]


class ChoicesIn(ApiModel):
    """The sizes and colours that a product has from now on (D-209). One that is not named any more is
    taken out; orders with it go on. Both lists empty: it has one version again, `quantity` pieces."""

    differs_in: DiffersInList = Field(default_factory=list)
    choices: ChoiceList = Field(default_factory=list)
    quantity: Quantity | None = None
    # Another price of all; null: as before.
    price_santim: PriceSantim | None = None


class CountIn(ApiModel):
    offer_id: uuid.UUID
    on_hand: Quantity


class CountsIn(ApiModel):
    """How many of each size are in the shop now; those that are not named stay as they are."""

    counts: Annotated[list[CountIn], Field(min_length=1, max_length=60)]


class PhotoColourIn(ApiModel):
    colour: ChoiceWord | None


class ListingIn(ApiModel):
    """A shop's own listing of anything legal (D-114), sent from a phone in a
    few steps. One language is enough, Amharic or English (D-147): a title and a
    description in either. Where one is missing, buyers read the other."""

    category_id: uuid.UUID
    title_en: ListingTitle | None = None
    title_am: ListingTitle | None = None
    description_en: ListingDescription | None = None
    description_am: ListingDescription | None = None
    condition: ConditionText = "new"
    handmade: bool = False
    price_santim: PriceSantim
    # What the price is for, and what is counted: pieces, kilos and so on (D-215).
    unit: UnitCode = "piece"
    most_per_order: MostPerOrder | None = None
    # How many are on the shelf; 0 when made to order.
    quantity: Quantity = 0
    # Made to order: the days the shop needs to make one. Null: sold from stock.
    made_to_order_days: MadeToOrderDays | None = None
    warranty_months: WarrantyMonths = 0
    warranty_note: WarrantyNote | None = None
    # As with every product of a shop (D-182); nothing of a digital one is carried.
    delivers_by_seller_rider: bool = True
    delivers_by_partner_courier: bool = False
    offers_shop_collection: bool = True
    # Brought to nobody in another town (D-180).
    own_town_only: bool = False
    # A digital item (D-115): a file MarkX keeps (added next, with its own
    # upload), a licence key typed for each buyer, or the shop's own link.
    # The delivery choices above do not apply to it.
    digital_delivery: DigitalKind | None = None
    # The shop's https download link, for a link listing only.
    digital_link: DigitalLink | None = None
    # Several sizes or colours (D-209). Then `quantity` counts for nothing.
    differs_in: DiffersInList = Field(default_factory=list)
    choices: ChoiceList = Field(default_factory=list)
    # The colour that each photo shows, in the order of the photos; null: no one colour.
    photo_colours: Annotated[list[ChoiceWord | None], Field(max_length=20)] = Field(
        default_factory=list
    )
    # The shop has read the list of things never sold on MarkX.
    accepts_banned_list: Literal[True]

    @model_validator(mode="after")
    def _in_one_language_at_least(self) -> Self:
        if not (self.title_en or self.title_am):
            raise ValueError("a title is needed, in Amharic or in English")
        if not (self.description_en or self.description_am):
            raise ValueError("a description is needed, in Amharic or in English")
        return self


class DigitalLinkIn(ApiModel):
    """A new download link for a digital link listing (D-115)."""

    link: DigitalLink


class DigitalFileOut(ApiModel):
    """The file a digital listing sells, as its shop sees it (D-115)."""

    file_name: str
    content_type: str
    size_bytes: int
    added_at: datetime


class ListingUpdateIn(ApiModel):
    """Only the fields sent change. `made_to_order_days: null` means "no
    longer made to order". Price, stock and delivery use the offer's routes. Words
    sent empty or null are taken away: buyers read the other language's (D-147)."""

    title_en: ListingTitle | None = None
    title_am: ListingTitle | None = None
    description_en: ListingDescription | None = None
    description_am: ListingDescription | None = None
    handmade: bool | None = None
    made_to_order_days: MadeToOrderDays | None = None
    # The price is for another thing then: a cart asks its buyer, as with a new price (D-215).
    unit: UnitCode | None = None


class ListingPhotoOut(ApiModel):
    id: uuid.UUID
    status: str
    position: int
    thumb_url: str | None
    main_url: str | None
    # The colour that it shows (D-209), as it is kept and as it is called.
    colour: str | None = None
    colour_label: str | None = None


class SellerListingOut(ApiModel):
    """One of the shop's own listings, for its list."""

    product_id: uuid.UUID
    offer_id: uuid.UUID
    slug: str
    title: str
    # The listing: approved (live), archived (ended or taken out by staff).
    status: str
    # Its offer: active, paused, stale or removed.
    offer_status: str
    # Taken down by staff (D-032): the reason the shop is given.
    removed_by_staff: bool
    price_santim: int
    unit: UnitCode
    # The lowest price, where some of its sizes cost more (D-209); null: they all cost the same.
    price_from_santim: int | None = None
    available: int
    made_to_order_days: int | None
    # A digital item (D-115): "file", "key" or "link".
    digital_delivery: DigitalKind | None = None
    handmade: bool
    condition: str
    thumb_url: str | None
    # In how many sizes or colours it comes (D-209); 0: it has one version.
    choice_count: int = 0
    # Live for buyers now: approved, a ready photo, an active offer.
    shown_to_buyers: bool
    created_at: datetime


class DiffersOut(ApiModel):
    kind: Literal["size", "colour", "own"]
    name: str


class CameBackOut(ApiModel):
    label: str = Field(description="Empty: from before the product had sizes.")
    pieces: int


class SellerListingDetailOut(SellerListingOut):
    title_en: str
    title_am: str
    description_en: str
    description_am: str
    category_id: uuid.UUID
    category_name: str
    most_per_order: int | None
    warranty_months: int
    warranty_note: str | None
    delivers_by_seller_rider: bool
    delivers_by_partner_courier: bool
    offers_shop_collection: bool
    own_town_only: bool = False
    on_hand: int
    # A digital item (D-115): the file it sells (null until added), or the
    # shop's own link. Only the shop sees either.
    digital_file: DigitalFileOut | None = None
    digital_link: str | None = None
    photos: list[ListingPhotoOut]
    # Its sizes and colours (D-209), and pieces of a size that is not sold any more which came back
    # to the shop: no size counts them.
    differs_in: list[DiffersOut] = Field(default_factory=list)
    choices: list[SellerChoiceOut] = Field(default_factory=list)
    came_back: list[CameBackOut] = Field(default_factory=list)


class StaffListingOut(ApiModel):
    """A shop's own listing, for staff who moderate listings (D-114): every
    new listing goes live at once and is looked at afterwards."""

    product_id: uuid.UUID
    offer_id: uuid.UUID
    slug: str
    title: str
    status: str
    offer_status: str
    store_slug: str
    store_name: str
    price_santim: int
    unit: UnitCode
    made_to_order_days: int | None
    # A digital item (D-115): "file", "key" or "link".
    digital_delivery: DigitalKind | None = None
    handmade: bool
    condition: str
    thumb_url: str | None
    shown_to_buyers: bool
    open_reports: int
    created_at: datetime


class WrongGoodsOut(ApiModel):
    """Of a shop's delivered orders, how many ended with all of the money back, with a part of it and
    with another piece, and how much was given back in all (D-189)."""

    delivered: int
    all_back: int
    part_back: int
    another_piece: int
    given_back_santim: int


class ShopToCallOut(ApiModel):
    seller_id: uuid.UUID
    store_name: str
    # How to reach them: the shop's own number, and who owns it.
    contact_phone: str
    owner_name: str | None
    owner_on_telegram: bool
    hidden: int
    soon: int
    first_day: date | None
    hidden_from: date | None
    # The last day on which MarkX wrote to the shop about it.
    told_on: date | None
    # Since when MarkX has it as away, because orders passed without an answer (D-171).
    away_since: datetime | None = None
    # How many questions of buyers wait too long for its answer, and since when the first (D-172).
    questions: int = 0
    questions_since: datetime | None = None
    wrong_goods: WrongGoodsOut | None = Field(
        default=None,
        description="Its goods are often wrong: the numbers of the orders that were handed over in "
        "the last `wrong_goods_days` days (D-189).",
    )


class ShopsToCallOut(ApiModel):
    limit_days: int
    # A shop is on the list when some of its products go within so many days.
    soon_days: int
    # There are more than these.
    more: bool
    wrong_goods_days: int
    shops: list[ShopToCallOut]
