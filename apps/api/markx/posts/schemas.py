"""What the page of a shop's own posts reads and sends (D-210)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import Field

from markx.catalog.units import UnitCode
from markx.core.schemas import ApiModel
from markx.offers.schemas import (
    ChoiceWord,
    ConditionText,
    ListingDescription,
    ListingTitle,
    MadeToOrderDays,
    PriceSantim,
    Quantity,
)
from markx.posts.reading import TEXT_MAX


class ForAllIn(ApiModel):
    """What holds for all posts of the shop, said once."""

    # Of each product; of each size, where a post names sizes. Null: not said yet.
    pieces: Annotated[Quantity, Field(ge=1)] | None = None
    condition: ConditionText | None = None
    made_to_order_days: MadeToOrderDays | None = None
    delivers_by_seller_rider: bool = True
    delivers_by_partner_courier: bool = False
    offers_shop_collection: bool = True
    own_town_only: bool = False
    # "The posts and photos are our own, and we have read what is never sold here."
    own: bool = False


class ForAllOut(ForAllIn):
    pieces: int | None = None


class PostPhotoOut(ApiModel):
    id: uuid.UUID
    state: Literal["waiting", "ready", "failed"]
    url: str | None


class PostDraftOut(ApiModel):
    id: uuid.UUID
    state: Literal["draft", "wanted"]
    title: str
    description: str
    price_santim: int | None
    # What the price is for, and what is counted (D-215).
    unit: UnitCode
    # Where several stand in the post: the shop presses the right one.
    prices: list[int]
    category_id: uuid.UUID | None
    categories: list[uuid.UUID]
    condition: ConditionText | None
    pieces: int | None
    sizes: list[str]
    colours: list[str]
    # Telephone numbers, links and lines such as "call us": not in the description.
    left_out: list[str]
    # The post as it came.
    words: str
    missing: list[str]
    # Why it was not put up: the code of the listing form.
    problem: dict[str, Any] | None
    photos: list[PostPhotoOut]
    # When it goes by itself if nobody touches it.
    goes_on: datetime


class PostCountsOut(ApiModel):
    all: int
    ready: int
    need: int
    wanted: int


class PostDraftsOut(ApiModel):
    counts: PostCountsOut
    for_all: ForAllOut
    # Channels whose posts another shop brings too: staff look first.
    held_channels: list[str]
    drafts: list[PostDraftOut]
    more: bool
    # The bot to which posts are passed on; null while it is not prepared.
    bot: str | None


class DraftChangeIn(ApiModel):
    """Only what the shop wrote; the rest stays as it was read."""

    title: ListingTitle | None = None
    description: ListingDescription | None = None
    price_santim: PriceSantim | None = None
    unit: UnitCode | None = None
    category_id: uuid.UUID | None = None
    condition: ConditionText | None = None
    pieces: Annotated[Quantity, Field(ge=1)] | None = None
    sizes: Annotated[list[ChoiceWord], Field(max_length=40)] | None = None
    colours: Annotated[list[ChoiceWord], Field(max_length=20)] | None = None


DraftIds = Annotated[list[uuid.UUID], Field(min_length=1, max_length=500)]


class PutUpIn(ApiModel):
    # Null: everything that is complete.
    ids: DraftIds | None = None


class PutUpOut(ApiModel):
    up: int
    need: int


class ThrowAwayIn(ApiModel):
    ids: DraftIds


class PastedIn(ApiModel):
    text: Annotated[str, Field(min_length=1, max_length=TEXT_MAX)]


class PastedOut(ApiModel):
    title: str
    description: str
    price_santim: int | None
    unit: UnitCode
    prices: list[int]
    category_id: uuid.UUID | None
    categories: list[uuid.UUID]
    condition: ConditionText | None
    sizes: list[str]
    colours: list[str]
    left_out: list[str]
    asks: list[str]


class ChannelShopOut(ApiModel):
    seller_id: uuid.UUID
    shop: str
    slug: str | None
    state: Literal["open", "held", "allowed", "refused"]
    shop_since: datetime
    brought_at: datetime
    drafts: int
    listed: int


class ChannelOut(ApiModel):
    channel_id: str
    title: str
    name: str | None
    shops: list[ChannelShopOut]


class ChannelDecisionIn(ApiModel):
    allow: bool
    note: Annotated[str, Field(min_length=3, max_length=500)]
