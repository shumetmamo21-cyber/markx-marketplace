from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from markx.accounts.deps import Principal, SellerContext, require_seller, require_staff
from markx.accounts.permissions import SellerCapability, StaffCapability
from markx.core.http import Db
from markx.delivery import places, places_desk, selectors, service, shops
from markx.delivery.models import DeliveryMode
from markx.delivery.schemas import (
    AddedTownOut,
    AreaActiveIn,
    AreaIn,
    AreaOut,
    Code,
    DeliveryPriceIn,
    PickUpOnlyOut,
    PlacesOut,
    RateIn,
    RateOut,
    RegionIn,
    RegionOut,
    SendTooIn,
    SendTooOut,
    ShopDeliveryIn,
    ShopDeliveryOut,
    StaffPlacesOut,
    StaffTownOut,
    TownIn,
    TownsOut,
    TownUpdateIn,
    ZoneIn,
    ZoneOut,
    ZoneUpdateIn,
)
from markx.offers import selectors as offer_selectors
from markx.offers import service as offers
from markx.sellers import buyer_payments
from markx.sellers.models import Seller

router = APIRouter(prefix="/delivery", tags=["delivery"])
admin_router = APIRouter(prefix="/admin/delivery", tags=["admin: delivery"])
seller_router = APIRouter(prefix="/seller/{seller_id}", tags=["seller: delivery"])
LangQuery = Annotated[str, Query(pattern="^(am|en)$")]
ShopEditor = Annotated[SellerContext, Depends(require_seller(SellerCapability.EDIT_STORE))]

# Blueprint C.4: only the super administrator and operations change zones and rates.
DeliveryStaff = Annotated[
    Principal, Depends(require_staff(StaffCapability.CHANGE_DELIVERY_AND_RISK))
]


def _zone_out(view: selectors.ZoneView) -> ZoneOut:
    return ZoneOut(
        id=view.zone.id,
        code=view.zone.code,
        name_am=view.zone.name_am,
        name_en=view.zone.name_en,
        position=view.zone.position,
        is_active=view.zone.is_active,
        areas=[AreaOut.model_validate(a) for a in view.areas],
        rates=[RateOut.model_validate(r) for r in view.rates],
    )


@router.get("/zones", response_model=list[ZoneOut])
def list_public_zones(db: Db, response: Response) -> list[ZoneOut]:
    """The active zones of Addis Ababa with their neighbourhoods and MarkX's fees, which are
    shown before checkout (blueprint D.13). A sub-city with no active
    neighbourhood is left out: no address can be in it, and an area list never
    shows it as an empty heading (D-113)."""
    # Public reference data: safe for the edge to cache briefly (blueprint F.1).
    response.headers["Cache-Control"] = "public, max-age=60"
    return [_zone_out(v) for v in selectors.list_zones(db, active_only=True) if v.areas]


@router.get("/places", response_model=PlacesOut)
def list_places(db: Db, response: Response) -> PlacesOut:
    """Every place in Ethiopia to which goods can go (D-180), in both languages: the towns, the
    neighbourhoods of Addis Ababa, and "another place" of each region, whose name is typed.
    Fetched when somebody opens the list, and not before."""
    response.headers["Cache-Control"] = "public, max-age=300"
    return PlacesOut.model_validate(places.everywhere(db))


@router.get("/towns", response_model=TownsOut)
def list_towns(db: Db, response: Response) -> TownsOut:
    """Every town in which a shop can stand (D-180)."""
    response.headers["Cache-Control"] = "public, max-age=300"
    return TownsOut.model_validate(places.towns(db))


# -- the shop says where it sends (D-180) ------------------------------------------------------------


def _said(db: Session, seller: Seller) -> ShopDeliveryOut:
    return ShopDeliveryOut.model_validate(
        {
            **shops.answer(db, seller),
            "buyers_can_pay": buyer_payments.written(db, seller.id),
        }
    )


@seller_router.get("/delivery", response_model=ShopDeliveryOut)
def read_shop_delivery(
    context: Annotated[SellerContext, Depends(require_seller())], db: Db
) -> ShopDeliveryOut:
    """For every member: whoever puts up a product has to know where it goes."""
    return _said(db, context.seller)


@seller_router.put("/delivery", response_model=ShopDeliveryOut)
def say_shop_delivery(
    body: ShopDeliveryIn, context: ShopEditor, request: Request, db: Db
) -> ShopDeliveryOut:
    """Where the shop sends, who carries it, the price and the days: the whole answer at once.
    Orders that were placed before keep theirs."""

    def price(one: DeliveryPriceIn | None) -> shops.Price | None:
        return shops.Price(one.carrier, one.fee_santim, one.days) if one is not None else None

    shops.say(
        db, context.principal.actor(request), context.seller,
        shops.Said(
            own_town=body.own_town, own=price(body.own), other_towns=body.other_towns,
            carrier=body.carrier, others=price(body.others),
            prices=[
                shops.OtherPrice(one.region, one.town, one.fee_santim, one.days)
                for one in body.prices
            ],
        ),
    )  # fmt: skip
    return _said(db, context.seller)


@seller_router.get("/delivery/pick-up-only", response_model=list[PickUpOnlyOut])
def list_pick_up_only(context: ShopEditor, db: Db, lang: LangQuery = "am") -> list[PickUpOnlyOut]:
    """The products for pick-up only about which the shop is asked, the newest first (D-182)."""
    ids = shops.pick_up_only(db, context.seller)
    return [
        PickUpOnlyOut.model_validate(one)
        for one in offer_selectors.names_of(db, context.seller.id, ids, lang)
    ]


@seller_router.post("/delivery/pick-up-only", response_model=SendTooOut)
def send_pick_up_only(body: SendTooIn, context: ShopEditor, request: Request, db: Db) -> SendTooOut:
    """Whether they are sent too, from now on: all, those that the shop chose, or none. It is asked
    once, and without this answer no product changes (D-182)."""
    offers.require_trading(context.seller)
    only = {"all": None, "chosen": body.offer_ids, "none": []}[body.which]
    return SendTooOut(
        sent=shops.send_too(db, context.principal.actor(request), context.seller, only)
    )


# -- staff: the places (D-180) -----------------------------------------------------------------------


@admin_router.get("/places", response_model=StaffPlacesOut)
def list_places_for_staff(_: DeliveryStaff, db: Db) -> StaffPlacesOut:
    """Every town with its names, and the names that somebody typed because they are not there."""
    return StaffPlacesOut.model_validate(places_desk.for_staff(db))


@admin_router.post("/towns", response_model=AddedTownOut, status_code=201)
def add_town(body: TownIn, staff: DeliveryStaff, request: Request, db: Db) -> AddedTownOut:
    """Whoever typed its name before stands in it from now on."""
    return AddedTownOut.model_validate(
        places_desk.add_town(
            db, staff.actor(request), region_code=body.region, name_am=body.name_am,
            name_en=body.name_en, other_names=body.other_names,
        )
    )  # fmt: skip


@admin_router.patch("/towns/{town_id}", response_model=StaffTownOut)
def change_town(
    town_id: uuid.UUID, body: TownUpdateIn, staff: DeliveryStaff, request: Request, db: Db
) -> StaffTownOut:
    return StaffTownOut.model_validate(
        places_desk.change_town(
            db, staff.actor(request), town_id, region_code=body.region, name_am=body.name_am,
            name_en=body.name_en, other_names=body.other_names, is_active=body.is_active,
        )
    )  # fmt: skip


@admin_router.patch("/regions/{code}", response_model=RegionOut)
def change_region(
    code: Code, body: RegionIn, staff: DeliveryStaff, request: Request, db: Db
) -> RegionOut:
    return RegionOut.model_validate(
        places_desk.change_region(
            db, staff.actor(request), code, name_am=body.name_am, name_en=body.name_en
        )
    )


# -- staff: the areas of Addis Ababa and MarkX's prices -----------------------------------------------


@admin_router.get("/zones", response_model=list[ZoneOut])
def list_all_zones(_: DeliveryStaff, db: Db) -> list[ZoneOut]:
    return [_zone_out(v) for v in selectors.list_zones(db, active_only=False)]


def _one_zone(db: Db, zone_id: uuid.UUID) -> ZoneOut:
    view = next(v for v in selectors.list_zones(db, active_only=False) if v.zone.id == zone_id)
    return _zone_out(view)


@admin_router.post("/zones", response_model=ZoneOut, status_code=201)
def create_zone(body: ZoneIn, staff: DeliveryStaff, request: Request, db: Db) -> ZoneOut:
    zone = service.create_zone(
        db, staff.actor(request), code=body.code, name_am=body.name_am,
        name_en=body.name_en, position=body.position,
    )  # fmt: skip
    return _one_zone(db, zone.id)


@admin_router.patch("/zones/{zone_id}", response_model=ZoneOut)
def update_zone(
    zone_id: uuid.UUID, body: ZoneUpdateIn, staff: DeliveryStaff, request: Request, db: Db
) -> ZoneOut:
    service.update_zone(
        db, staff.actor(request), zone_id, name_am=body.name_am, name_en=body.name_en,
        position=body.position, is_active=body.is_active,
    )  # fmt: skip
    return _one_zone(db, zone_id)


@admin_router.post("/zones/{zone_id}/areas", response_model=AreaOut, status_code=201)
def create_area(
    zone_id: uuid.UUID, body: AreaIn, staff: DeliveryStaff, request: Request, db: Db
) -> AreaOut:
    area = service.create_area(
        db, staff.actor(request), zone_id, name_am=body.name_am, name_en=body.name_en,
        position=body.position,
    )  # fmt: skip
    return AreaOut.model_validate(area)


@admin_router.patch("/areas/{area_id}", response_model=AreaOut)
def set_area_active(
    area_id: uuid.UUID, body: AreaActiveIn, staff: DeliveryStaff, request: Request, db: Db
) -> AreaOut:
    area = service.set_area_active(db, staff.actor(request), area_id, is_active=body.is_active)
    return AreaOut.model_validate(area)


@admin_router.put("/zones/{zone_id}/rates", response_model=RateOut)
def set_rate(
    zone_id: uuid.UUID, body: RateIn, staff: DeliveryStaff, request: Request, db: Db
) -> RateOut:
    rate = service.set_rate(
        db, staff.actor(request), zone_id, method=DeliveryMode(body.method),
        fee_santim=body.fee_santim, promised_hours=body.promised_hours, is_active=body.is_active,
    )  # fmt: skip
    return RateOut.model_validate(rate)
