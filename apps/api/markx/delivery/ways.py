"""How goods come from a shop to a buyer, for how much and in how many days (D-180).

This is the only place that knows it. Search, a product's page, the cart and the checkout all ask
here, so that no page says another price than the one that is paid.

A buyer's place is a zone: a part of Addis Ababa, or the whole of another town. Into it leads:

* **MarkX's price** for that zone and that way (`delivery_rates`), from a shop in the same town that
  says so or says nothing at all. Staff set such prices in Addis Ababa only, area by area; where they
  have set none, nothing is brought at MarkX's price and no page says so (D-182).
* **the shop's own price** (`shop_deliveries`): one for its own town, one for other towns, and other
  ones for single regions and towns: the town goes before its region, the region before the rest.
* **nothing.** Then the buyer fetches the goods at the shop, or cannot have them.

So a shop that says nothing sends nowhere, but for the areas of Addis Ababa that have a price. What a
shop does not bring to some part of its own town can always be collected there, whatever its product
says: otherwise its neighbours could not have it at all.

A price of the shop's above the highest that MarkX allows (`delivery.max_fee_santim`) is no way: the
3% is on the goods, and nobody hides the price of the goods in the delivery. The shop's page says so.

Two places that are not on the list are two towns, also when their names are typed alike: staff put
the town on the list, and from then on it is one (PROVISIONAL P-180-6).
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from dataclasses import dataclass

from sqlalchemy import (
    ColumnElement,
    Subquery,
    and_,
    case,
    exists,
    false,
    func,
    literal,
    or_,
    select,
    true,
    union_all,
)
from sqlalchemy.orm import Session, aliased

from markx.core import settings_store
from markx.core.errors import NotFound
from markx.delivery.models import (
    ADDIS_ABABA_TOWN,
    DeliveryArea,
    DeliveryMode,
    DeliveryRate,
    DeliveryZone,
    ShopDelivery,
    ShopDeliveryPrice,
    Town,
)
from markx.offers.models import Offer
from markx.sellers.models import Seller


@dataclass(frozen=True, slots=True)
class Place:
    """Where the goods should go."""

    zone: DeliveryZone
    town: Town


@dataclass(frozen=True, slots=True)
class Way:
    """One way of one shop into one place."""

    method: DeliveryMode
    fee_santim: int
    hours: int
    # At the shop's own price, and not at MarkX's.
    by_shop: bool
    same_town: bool

    def carries(self, offer: Offer) -> bool:
        """Whether this product goes this way, as `carries` says it in SQL."""
        if not self.by_shop:
            return (
                offer.delivers_by_seller_rider
                if self.method == DeliveryMode.SELLER_RIDER
                else offer.delivers_by_partner_courier
            )
        return is_sent(offer) and (self.same_town or not offer.own_town_only)


def is_sent(offer: Offer) -> bool:
    """Not one that is only to be fetched at the shop."""
    return offer.delivers_by_seller_rider or offer.delivers_by_partner_courier


def place_of(db: Session, zone_code: str) -> Place:
    found = db.execute(
        select(DeliveryZone, Town)
        .join(Town, Town.id == DeliveryZone.town_id)
        .where(DeliveryZone.code == zone_code, DeliveryZone.is_active)
    ).first()
    if found is None:
        raise NotFound("zone_not_found", "That delivery zone was not found.")
    return place_in(db, found[0], found[1])


def place_in(db: Session, zone: DeliveryZone, town: Town) -> Place:
    """ "Another place" in Addis Ababa is in Addis Ababa: whoever stands or sends there does so to it
    too, also before MarkX's staff have entered a neighbourhood (D-207)."""
    addis = db.get(Town, ADDIS_ABABA_TOWN) if town.is_other else None
    return Place(zone, addis if addis is not None and addis.region_id == town.region_id else town)


def ways(db: Session, to: Place) -> Subquery:
    """Every way of every shop into one place: `seller_id`, `method`, `fee`, `hours`, `by_shop` and
    `same_town`. Which products of the shop go that way: `carries`."""
    most = settings_store.get_int(db, "delivery.max_fee_santim")
    said, town, region = ShopDelivery, aliased(ShopDeliveryPrice), aliased(ShopDeliveryPrice)
    of_the_same_town = Seller.town_id == to.town.id if not to.town.is_other else false()
    fee = case(
        (town.id.is_not(None), town.fee_santim),
        (region.id.is_not(None), region.fee_santim),
        else_=said.other_fee_santim,
    )
    days = case(
        (town.id.is_not(None), town.days),
        (region.id.is_not(None), region.days),
        else_=said.other_days,
    )
    found = [
        select(
            Seller.id.label("seller_id"),
            said.own_carrier.label("method"),
            said.own_fee_santim.label("fee"),
            (said.own_days * 24).label("hours"),
            true().label("by_shop"),
            true().label("same_town"),
        )
        .join(said, said.seller_id == Seller.id)
        .where(of_the_same_town, said.own_town == "shop", said.own_fee_santim <= most),
        select(Seller.id, said.other_carrier, fee, days * 24, true(), false())
        .join(said, said.seller_id == Seller.id)
        .outerjoin(town, and_(town.seller_id == Seller.id, town.town_id == to.town.id))
        .outerjoin(region, and_(region.seller_id == Seller.id, region.region_id == to.town.region_id))
        .where(
            ~of_the_same_town,
            said.other_towns != "none",
            func.coalesce(town.sends, region.sends, said.other_towns == "all"),
            fee <= most,
        ),
    ]  # fmt: skip
    if to.town.markx_prices:
        found.append(
            select(
                Seller.id, DeliveryRate.method, DeliveryRate.fee_santim,
                DeliveryRate.promised_hours, false(), true(),
            )
            .join(DeliveryRate, and_(DeliveryRate.zone_id == to.zone.id, DeliveryRate.is_active))
            .outerjoin(said, said.seller_id == Seller.id)
            .where(of_the_same_town, func.coalesce(said.own_town, "markx") == "markx")
        )  # fmt: skip
    return union_all(*found).subquery("ways")


def carries(way: Subquery) -> ColumnElement[bool]:
    """Joins `Offer` to the `ways` that it goes."""
    sent = or_(Offer.delivers_by_seller_rider, Offer.delivers_by_partner_courier)
    return and_(
        way.c.seller_id == Offer.seller_id,
        case(
            (way.c.by_shop, and_(sent, or_(way.c.same_town, ~Offer.own_town_only))),
            (way.c.method == DeliveryMode.SELLER_RIDER.value, Offer.delivers_by_seller_rider),
            else_=Offer.delivers_by_partner_courier,
        ),
    )


def of_shops(
    db: Session, to: Place, seller_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, list[Way]]:
    """The ways of these shops into one place, the cheapest first."""
    if not seller_ids:
        return {}
    way = ways(db, to)
    out: dict[uuid.UUID, list[Way]] = {}
    for row in db.execute(
        select(way)
        .where(way.c.seller_id.in_(list(seller_ids)))
        .order_by(way.c.fee, way.c.hours, way.c.method.desc())
    ):
        out.setdefault(row.seller_id, []).append(
            Way(DeliveryMode(row.method), int(row.fee), int(row.hours), row.by_shop, row.same_town)
        )
    return out


# -- what a shop says, whatever the place --------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Sends:
    """Where a shop sends at all: into its own town at MarkX's price, at its own, or not; and
    whether it sends to other towns."""

    own_town: str
    other_towns: str
    # Only at MarkX's price: for each part of the town, the ways that have a price there (D-182).
    parts: tuple[frozenset[str], ...] = ()

    @property
    def whole_town(self) -> bool:
        """False: MarkX has a price for some parts of the town only."""
        return self.own_town != "markx" or all(self.parts)

    def brought(self, offer: Offer) -> bool:
        """Whether this product is brought to somebody in the shop's own town."""
        if self.own_town == "markx":
            return any(part & _goes(offer) for part in self.parts)
        return self.own_town != "none" and is_sent(offer)

    def collected(self, offer: Offer) -> bool:
        """Whether the buyer may fetch this product at the shop."""
        if offer.digital_delivery is not None:
            return False
        if offer.offers_shop_collection or self.own_town == "none":
            return True
        return any(not part & _goes(offer) for part in self.parts)


def _goes(offer: Offer) -> frozenset[str]:
    """The ways of MarkX's prices that this product goes."""
    chosen = {
        DeliveryMode.SELLER_RIDER.value: offer.delivers_by_seller_rider,
        DeliveryMode.PARTNER_COURIER.value: offer.delivers_by_partner_courier,
    }
    return frozenset(way for way, goes in chosen.items() if goes)


def _is_served() -> ColumnElement[bool]:
    """A part of a town to which goods can go: it is active, and somebody can live there."""
    return and_(
        DeliveryZone.is_active,
        exists().where(DeliveryArea.zone_id == DeliveryZone.id, DeliveryArea.is_active),
    )


def markx_parts(db: Session) -> tuple[frozenset[str], ...]:
    """For each part of Addis Ababa, the ways for which staff have set a price (D-182)."""
    return tuple(
        frozenset(way for way in found if way is not None)
        for found in db.scalars(
            select(func.array_agg(DeliveryRate.method))
            .select_from(DeliveryZone)
            .join(Town, Town.id == DeliveryZone.town_id)
            .outerjoin(
                DeliveryRate, and_(DeliveryRate.zone_id == DeliveryZone.id, DeliveryRate.is_active)
            )
            .where(Town.markx_prices, _is_served())
            .group_by(DeliveryZone.id)
        )
    )


def _has_a_price() -> ColumnElement[bool]:
    """Staff have set MarkX's price for some part of this `Town`."""
    return and_(
        Town.markx_prices,
        select(DeliveryRate.id)
        .join(DeliveryZone, DeliveryZone.id == DeliveryRate.zone_id)
        .where(DeliveryZone.town_id == Town.id, DeliveryRate.is_active, _is_served())
        .correlate(Town)
        .exists(),
    )


def _own_town(db: Session) -> ColumnElement[str]:
    """What holds in the shop's own town, also where it says nothing or a price that is too high."""
    said = func.coalesce(ShopDelivery.own_town, "markx")
    most = settings_store.get_int(db, "delivery.max_fee_santim")
    return case(
        (and_(said == "markx", ~_has_a_price()), literal("none")),
        (ShopDelivery.own_fee_santim > most, literal("none")),
        else_=said,
    )


def sends(db: Session, seller_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, Sends]:
    if not seller_ids:
        return {}
    rows = db.execute(
        select(
            Seller.id,
            _own_town(db).label("own_town"),
            func.coalesce(ShopDelivery.other_towns, "none").label("other_towns"),
        )
        .join(Town, Town.id == Seller.town_id)
        .outerjoin(ShopDelivery, ShopDelivery.seller_id == Seller.id)
        .where(Seller.id.in_(list(seller_ids)))
    ).all()
    parts = markx_parts(db) if any(row.own_town == "markx" for row in rows) else ()
    return {
        row.id: Sends(row.own_town, row.other_towns, parts if row.own_town == "markx" else ())
        for row in rows
    }


def collected(db: Session) -> ColumnElement[bool]:
    """`Sends.collected`, as a condition on `Offer`."""
    shop = aliased(Seller)
    # A part of Addis Ababa into which this product does not go at MarkX's price.
    left_out = (
        select(DeliveryZone.id)
        .where(
            DeliveryZone.town_id == Town.id,
            _is_served(),
            ~exists()
            .where(
                DeliveryRate.zone_id == DeliveryZone.id,
                DeliveryRate.is_active,
                or_(
                    and_(
                        DeliveryRate.method == DeliveryMode.SELLER_RIDER.value,
                        Offer.delivers_by_seller_rider,
                    ),
                    and_(
                        DeliveryRate.method == DeliveryMode.PARTNER_COURIER.value,
                        Offer.delivers_by_partner_courier,
                    ),
                ),
            )
            .correlate(DeliveryZone, Offer),
        )
        .correlate(Town, Offer)
        .exists()
    )
    held = _own_town(db)
    not_brought = (
        select(or_(held == "none", and_(held == "markx", left_out)))
        .select_from(shop)
        .join(Town, Town.id == shop.town_id)
        .outerjoin(ShopDelivery, ShopDelivery.seller_id == shop.id)
        .where(shop.id == Offer.seller_id)
        .correlate(Offer)
        .scalar_subquery()
    )
    return and_(Offer.digital_delivery.is_(None), or_(Offer.offers_shop_collection, not_brought))
