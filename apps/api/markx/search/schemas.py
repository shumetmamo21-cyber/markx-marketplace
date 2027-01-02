from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StringConstraints

from markx.catalog.units import UnitCode
from markx.core.schemas import ApiModel, PhoneText

Words = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]


class ProductCardOut(ApiModel):
    """The product card used everywhere (blueprint D.9)."""

    product_id: uuid.UUID
    slug: str
    name: str
    brand: str | None
    category_path: str
    # The lowest price in stock ("from ETB"); null when nothing is in stock.
    min_price_santim: int | None
    offer_count: int
    seller_count: int
    best_seller_level: int
    in_stock: bool
    price_is_fresh: bool
    # The first ready catalogue picture, small (D.9 "photo"; D-062); null
    # until the product has one (D-074).
    thumb_url: str | None


class DeliveredToZoneOut(ApiModel):
    """One result delivered to the buyer's zone (C-03; D-107): the cheapest
    price plus delivery to the door there, in santim, and the fastest
    promised delivery, in hours."""

    product_id: uuid.UUID
    total_santim: int
    fastest_hours: int


class CardFactsOut(ApiModel):
    """What a product card shows beside its name and photo (D-123), read at
    this moment: the price, the shop whose price it is, that shop's own level
    and how old the price is, all of one offer; and the product's rating, as
    its own page shows it. The offer is the one with the lowest price; with
    `zone`, the one that costs least brought to the door there. With a
    condition or a seller level chosen, it is one that has it. A product no
    shop offers names none; one nobody has rated has no average."""

    product_id: uuid.UUID
    # Null when it is sold out everywhere.
    price_santim: int | None
    # What the price is for: a piece, a kilo and so on (D-215).
    unit: UnitCode = "piece"
    # False while the shop whose price it is takes no orders, because it is away; and from when it
    # does again, if somebody knows (D-171).
    takes_orders: bool = True
    orders_from: datetime | None = None
    # It costs more in another version or shop, and less in none: the price is
    # a "from".
    prices_differ: bool
    # One product in several sizes or colours, and some cost more (D-209): the card says "from".
    price_from: bool = False
    # Confirmed by that shop lately (`offers.sink_after_days`).
    price_is_fresh: bool
    store_slug: str | None
    store_name: str | None
    # That shop's own seller level; 0 without a shop.
    store_level: int
    # In how many more shops it can be ordered now.
    other_shops: int
    # The version it is the price of, when the product's page opens with
    # another one.
    variant_id: uuid.UUID | None
    # Nothing is brought to a door: the buyer gets it on MarkX (D-115).
    is_digital: bool
    # With `zone`: what bringing it there costs, and within how many hours it is promised, for the
    # total that `delivered` gives (`fastest_hours` may be a dearer one's).
    door_fee_santim: int | None = None
    door_hours: int | None
    # With `zone`, when no shop brings it there: whether it can be fetched at a shop in that town, or
    # cannot be had there at all (D-180).
    fetch_there: bool = False
    not_sent_there: bool = False
    # Two places, or null with no review.
    rating_average: float | None
    rating_count: int


class SearchOut(ApiModel):
    query: str
    total: int
    # What the place of `zone` is called (D-180).
    zone_name_am: str | None = None
    zone_name_en: str | None = None
    # The shop in which was searched, by its name (D-193); null for all of MarkX.
    store_name: str | None = None
    # The delivery zone the totals are for (C-03); null without one.
    zone_code: str | None = None
    # With a zone: the results on this page that are delivered there; a
    # result missing here is not delivered to that zone.
    delivered: list[DeliveredToZoneOut] = Field(default_factory=list)
    results: list[ProductCardOut]
    # Offered when nothing matched (D.8): the nearest products by spelling.
    did_you_mean: list[ProductCardOut]
    # Offered when nothing matched: goods of the same or a near kind that can be ordered (D-169).
    near: list[ProductCardOut] = Field(default_factory=list)
    # Nothing is near: `near` holds what can be ordered now in other categories.
    near_is_elsewhere: bool = False
    # Words of the search that none of the results has, such as a brand that nobody sells here.
    without: list[str] = Field(default_factory=list)
    # For each card above, in its order: its price, shop and rating (D-123).
    on_cards: list[CardFactsOut] = Field(default_factory=list)


class ShelvesOut(ApiModel):
    """The home page's rows of products a buyer can order now (D-123)."""

    popular: list[ProductCardOut]
    newest: list[ProductCardOut]
    best_prices: list[ProductCardOut]
    # Each product of the rows once: its price, shop and rating.
    on_cards: list[CardFactsOut]


class HomeOut(ApiModel):
    """The home page (D-179): its rows, each full or empty, and all the other products. No
    product stands in it twice. While fewer than 36 can be ordered now, the rows are empty and
    `others` holds all."""

    popular: list[ProductCardOut]
    newest: list[ProductCardOut]
    best_prices: list[ProductCardOut]
    others: list[ProductCardOut]
    # How many others there are: more than `others` holds while "Show more" leads on.
    others_total: int
    # The buyer's place, when one was given (D-180).
    zone_code: str | None = None
    # Each product of the page once: its price, shop and rating.
    on_cards: list[CardFactsOut]


class SuggestionOut(ApiModel):
    slug: str
    name: str
    # The language of the name, where it is not the one that was asked for (D-150).
    lang: Literal["am", "en"] | None


class ProductRequestIn(ApiModel):
    query: Words
    note: Note | None = None
    contact_phone: PhoneText | None = None


class ProductRequestOut(ApiModel):
    id: uuid.UUID
    status: str


class SynonymIn(ApiModel):
    term: Words
    expansion: Words


class SynonymOut(ApiModel):
    id: uuid.UUID
    term: str
    expansion: str
    term_normalized: str
    expansion_normalized: str
    created_at: datetime


# -- the words that mean the same (D-169) ---------------------------------------------------

WordCode = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=60)]
OneWord = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
What = Literal["goods", "who", "colour", "material", "size", "condition", "brand", "filler", "head"]


class MeaningIn(ApiModel):
    """One meaning: goods, or a word that stands around them, with every word for it."""

    what: What = "goods"
    # The slug of the category where such goods stand.
    category: WordCode | None = None
    # The codes of wider words: a sneaker is a shoe.
    broader: list[WordCode] = Field(default_factory=list, max_length=5)
    english: list[OneWord] = Field(default_factory=list, max_length=60)
    amharic: list[OneWord] = Field(default_factory=list, max_length=60)
    latin: list[OneWord] = Field(default_factory=list, max_length=60)


class MeaningOut(ApiModel):
    code: str
    what: What
    category: str | None
    broader: list[str]
    english: list[str]
    amharic: list[str]
    latin: list[str]
    is_active: bool
    # Staff wrote it, or changed what came with MarkX.
    by_staff: bool
    # MarkX brings a line of its own, which holds again when staff take theirs back.
    from_markx: bool


class MeaningsOut(ApiModel):
    total: int
    # How many kinds of goods the list knows now.
    goods: int
    words: list[MeaningOut]


class MeaningSwitchIn(ApiModel):
    is_active: bool


class ZeroResultOut(ApiModel):
    normalized: str
    searches: int
    last_searched_at: datetime
    example: str


# -- who asks for a product gets an answer (D-140) -----------------------------------------


class AskedOut(ApiModel):
    """One request. A number or an address in its words is left out ("…")."""

    id: uuid.UUID
    query: str
    note: str | None
    created_at: datetime
    # Told in MarkX and in Telegram when staff answer.
    signed_in: bool
    # There is a number, or one among the words: only `/open` gives it, to whoever may
    # see how to reach a buyer.
    says_how_to_reach: bool
    left_number: bool
    # Left a number and was not signed in: nobody has called yet.
    to_call: bool
    called_at: datetime | None
    # Called about "not yet", before "MarkX has it now" (D-150).
    called_before_at: datetime | None
    answer: str | None
    answer_note: str | None
    answered_at: datetime | None
    product_slug: str | None


class AskedGroupOut(ApiModel):
    # The oldest request that is shown: it stands for the group in an answer.
    id: uuid.UUID
    words: str
    # How many people asked for the same.
    asked: int
    first_at: datetime
    last_at: datetime
    # Requests of this group that are not listed below.
    more_requests: int
    requests: list[AskedOut]


class WishOut(ApiModel):
    words: str
    asked: int


class ReleasedOut(WishOut):
    id: uuid.UUID


class AskedListOut(ApiModel):
    # Whether this role may open the numbers and mark a call.
    sees_numbers: bool
    open: int
    to_call: int
    # There are more groups than these.
    more: bool
    groups: list[AskedGroupOut]
    # What shops read now, with the way to take it back.
    released: list[ReleasedOut]


class AskedOpenedOut(ApiModel):
    phone: str | None
    query: str
    note: str | None


class AskedAnswerIn(ApiModel):
    # The group, by one of its requests, and the newest request that was on the page.
    request_id: uuid.UUID
    seen_until: AwareDatetime
    answer: Literal["added", "not_yet"]
    # The product's address on MarkX, or its short name; for "added".
    product: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] | None = None
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] | None = None


class AskedCalledIn(ApiModel):
    """What the page said when somebody was called (D-150)."""

    answer: Literal["added", "not_yet", "called"] | None


class AskedAnsweredOut(ApiModel):
    answered: int


class ReleaseIn(ApiModel):
    words: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)]
