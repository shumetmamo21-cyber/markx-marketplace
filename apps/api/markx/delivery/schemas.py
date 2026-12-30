from __future__ import annotations

import uuid
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from markx.core.schemas import ApiModel

ZoneCode = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{1,39}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
# The most a delivery could plausibly cost: ETB 100,000.
FeeSantim = Annotated[int, Field(ge=0, le=10_000_000)]


class ZoneIn(ApiModel):
    code: ZoneCode
    name_am: Name
    name_en: Name
    position: int = Field(default=0, ge=0, le=10_000)


class ZoneUpdateIn(ApiModel):
    name_am: Name | None = None
    name_en: Name | None = None
    position: int | None = Field(default=None, ge=0, le=10_000)
    is_active: bool | None = None


class AreaIn(ApiModel):
    name_am: Name
    name_en: Name
    position: int = Field(default=0, ge=0, le=10_000)


class AreaActiveIn(ApiModel):
    is_active: bool


class RateIn(ApiModel):
    method: Literal["seller_rider", "partner_courier"]
    fee_santim: FeeSantim
    promised_hours: int = Field(ge=1, le=720)
    is_active: bool = True


class AreaOut(ApiModel):
    id: uuid.UUID
    zone_id: uuid.UUID
    name_am: str
    name_en: str
    is_active: bool


class RateOut(ApiModel):
    id: uuid.UUID
    method: str
    fee_santim: int
    promised_hours: int
    is_active: bool


class ZoneOut(ApiModel):
    id: uuid.UUID
    code: str
    name_am: str
    name_en: str
    position: int
    is_active: bool
    areas: list[AreaOut]
    rates: list[RateOut]


# -- the places of Ethiopia (D-180) ----------------------------------------------------------------

Code = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$", max_length=60)]
PlaceName = Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)]
Others = Annotated[str, StringConstraints(strip_whitespace=True, max_length=400)]


class RegionOut(ApiModel):
    code: str
    name_am: str
    name_en: str


class PlaceOut(ApiModel):
    """A place that a buyer can choose: a town, a neighbourhood of Addis Ababa, or "another place"
    of a region, whose name is typed."""

    zone: str
    area_id: uuid.UUID
    region: str
    name_am: str
    name_en: str
    others: str = Field(description='Other ways to write it, with ";" between.')
    in_am: str | None = Field(description="Of a neighbourhood: the town it lies in.")
    in_en: str | None
    is_other: bool


class PlacesOut(ApiModel):
    regions: list[RegionOut]
    places: list[PlaceOut]


class TownOut(ApiModel):
    code: str
    region: str
    name_am: str
    name_en: str
    others: str
    is_other: bool
    markx_prices: bool = Field(description="MarkX has delivery prices for its areas.")


class TownsOut(ApiModel):
    """Where a shop can stand."""

    regions: list[RegionOut]
    towns: list[TownOut]


class WhereOut(ApiModel):
    """A town in words: its name, or the one that was typed when the list does not have it."""

    town_code: str
    town_name_am: str
    town_name_en: str
    region_name_am: str
    region_name_en: str


# -- what a shop says of its deliveries (D-180) ----------------------------------------------------

Carrier = Literal["seller_rider", "transport"]
Days = Annotated[int, Field(ge=1, le=30)]


class DeliveryPriceIn(ApiModel):
    """Who carries it, for how much and in how many days."""

    carrier: Carrier
    fee_santim: FeeSantim
    days: Days


class DeliveryPriceOut(DeliveryPriceIn):
    pass


class PlacePriceIn(ApiModel):
    """Another price for one region or one town; without a price, the shop does not send there."""

    region: Code | None = None
    town: Code | None = None
    fee_santim: FeeSantim | None = None
    days: Days | None = None


class PlacePriceOut(PlacePriceIn):
    name_am: str
    name_en: str
    on_the_list: bool = Field(
        default=True, description="False: staff took this town off the list, so nobody chooses it."
    )


class ShopDeliveryIn(ApiModel):
    own_town: Literal["markx", "shop", "none"]
    own: DeliveryPriceIn | None = None
    other_towns: Literal["all", "some", "none"] = "none"
    carrier: Carrier | None = Field(
        default=None, description="Who carries what goes to other towns, wherever it goes."
    )
    others: DeliveryPriceIn | None = None
    prices: Annotated[list[PlacePriceIn], Field(max_length=100)] = Field(default_factory=list)


class ShopDeliveryPublicOut(WhereOut):
    """Where a shop stands and sends, for its buyers."""

    own_town: Literal["markx", "shop", "none"]
    whole_town: bool = Field(
        default=True,
        description="False beside `markx`: MarkX has a price for some parts of the town only, and in "
        "the others the goods are picked up (D-182).",
    )
    own: DeliveryPriceOut | None
    other_towns: Literal["all", "some", "none"]
    carrier: Carrier | None
    others: DeliveryPriceOut | None
    prices: list[PlacePriceOut]


class ShopDeliveryOut(ShopDeliveryPublicOut):
    """The same for the shop itself: what it said, and beside it what its buyers read now."""

    said: bool = Field(description="False: the shop has said nothing yet; this is what holds.")
    markx_prices: bool = Field(description="MarkX has a price for some area of its town.")
    markx_gone: bool = Field(
        default=False,
        description="The shop chose MarkX's price, and there is none in its town now: nothing is "
        "brought there until it says its own (D-182).",
    )
    max_fee_santim: int
    buyers: ShopDeliveryPublicOut
    too_dear: bool = Field(
        description="A price is above the highest that MarkX allows: nothing goes there."
    )
    buyers_can_pay: bool = Field(
        default=True,
        description="It is written where buyers pay the shop. What comes by bus is paid by phone "
        "(D-181): without it each buyer has to call and ask.",
    )
    pick_up_only: int = Field(
        default=0,
        description="So many products are for pick-up only although the shop sends now, and it has "
        "not said yet whether they are sent too (D-182). It is asked once.",
    )


class PickUpOnlyOut(ApiModel):
    """A product that is for pick-up only."""

    offer_id: uuid.UUID
    name: str
    variant_label: str
    thumb_url: str | None


class SendTooIn(ApiModel):
    """All of them are sent from now on, those that are named, or none."""

    which: Literal["all", "chosen", "none"]
    offer_ids: Annotated[list[uuid.UUID], Field(max_length=2_000)] = Field(default_factory=list)


class SendTooOut(ApiModel):
    sent: int


# -- staff: the places ------------------------------------------------------------------------------


class RegionIn(ApiModel):
    name_am: Name
    name_en: Name


class TownIn(ApiModel):
    region: Code
    name_am: Name
    name_en: Name
    other_names: Others = ""


class TownUpdateIn(ApiModel):
    region: Code | None = None
    name_am: Name | None = None
    name_en: Name | None = None
    other_names: Others | None = None
    is_active: bool | None = None


class StaffTownOut(ApiModel):
    id: uuid.UUID
    code: str
    region: str
    name_am: str
    name_en: str
    other_names: str
    is_active: bool


class AddedTownOut(StaffTownOut):
    addresses: int = Field(description="So many addresses that typed its name stand in it now.")
    shops: int


class TypedPlaceOut(ApiModel):
    """A name that somebody typed because the list does not have it."""

    region: str
    name: str
    addresses: int
    shops: int
    orders: int


class StaffPlacesOut(ApiModel):
    regions: list[RegionOut]
    towns: list[StaffTownOut]
    typed: list[TypedPlaceOut]


class ShopTownIn(ApiModel):
    town: Code
    place_name: PlaceName | None = None
