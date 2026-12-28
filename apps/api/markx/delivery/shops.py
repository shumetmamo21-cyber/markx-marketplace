"""Where a shop sends, who carries it, for how much and in how many days: what the shop says of it
(D-180). What follows from it for one buyer is in `ways.py`.

An order keeps the price and the days that its buyer read. So a change here holds for the next order
only, and it waits for the checkouts that are running (the seller's row is their lock).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from markx.audit.service import Actor, record_by
from markx.core import settings_store
from markx.core.errors import ValidationFailed
from markx.delivery import places
from markx.delivery.models import Region, ShopDelivery, ShopDeliveryPrice, Town
from markx.delivery.ways import sends
from markx.sellers.models import Seller

# So many single regions and towns a shop can name (PROVISIONAL P-180-7).
MOST_PRICES = 60


@dataclass(frozen=True, slots=True)
class Price:
    """Who carries it, for how much and in how many days."""

    carrier: str
    fee_santim: int
    days: int


@dataclass(frozen=True, slots=True)
class OtherPrice:
    """Another price for one region or one town, or no way there."""

    region: str | None
    town: str | None
    fee_santim: int | None
    days: int | None


@dataclass(frozen=True, slots=True)
class Said:
    own_town: str
    own: Price | None
    other_towns: str
    carrier: str | None
    others: Price | None
    prices: Sequence[OtherPrice]


def _refuse_too_dear(db: Session, fees: Sequence[int]) -> None:
    most = settings_store.get_int(db, "delivery.max_fee_santim")
    if any(fee > most for fee in fees):
        raise ValidationFailed(
            "delivery_fee_too_high",
            "This delivery price is above the highest that MarkX allows.",
            details={"max_santim": most},
        )


def say(db: Session, actor: Actor, seller: Seller, said: Said) -> None:
    """The whole answer at once: what is not in it holds no more."""
    seller = db.scalars(
        select(Seller)
        .where(Seller.id == seller.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    ).one()
    town = db.get_one(Town, seller.town_id)
    if said.own_town == "markx" and not town.markx_prices:
        raise ValidationFailed(
            "no_markx_prices", "MarkX has no delivery prices for your town: say your own."
        )
    if (said.own_town == "shop") != (said.own is not None):
        raise ValidationFailed(
            "delivery_price_missing", "Say who carries it, the price and the days."
        )
    if (said.other_towns == "none") != (said.carrier is None) or (said.other_towns == "all") != (
        said.others is not None
    ):
        raise ValidationFailed(
            "delivery_price_missing", "Say who carries it, the price and the days."
        )
    named = said.prices if said.other_towns != "none" else ()
    if said.other_towns == "some" and not any(one.fee_santim is not None for one in named):
        raise ValidationFailed(
            "delivery_place_missing", "Name at least one region or town to which you send."
        )
    _refuse_too_dear(
        db,
        [
            *(one.fee_santim for one in (said.own, said.others) if one is not None),
            *(one.fee_santim for one in named if one.fee_santim is not None),
        ],
    )
    rows = _rows(db, seller, town, named)

    before = _held(db, seller)
    row = db.get(ShopDelivery, seller.id)
    if row is None:
        row = ShopDelivery(seller_id=seller.id)
        db.add(row)
    row.own_town = said.own_town
    row.own_carrier = said.own.carrier if said.own else None
    row.own_fee_santim = said.own.fee_santim if said.own else None
    row.own_days = said.own.days if said.own else None
    row.other_towns = said.other_towns
    row.other_carrier = said.carrier
    row.other_fee_santim = said.others.fee_santim if said.others else None
    row.other_days = said.others.days if said.others else None
    row.said_by_user_id = actor.user_id
    row.said_at = datetime.now(UTC)
    db.flush()
    db.execute(delete(ShopDeliveryPrice).where(ShopDeliveryPrice.seller_id == seller.id))
    for region_id, town_id, one in rows:
        db.add(
            ShopDeliveryPrice(
                seller_id=seller.id, region_id=region_id, town_id=town_id,
                sends=one.fee_santim is not None, fee_santim=one.fee_santim, days=one.days,
            )
        )  # fmt: skip
    db.flush()
    after = _held(db, seller)
    if _plain(after) != _plain(before):
        record_by(
            db, actor, "shop_delivery.set", "seller", seller.id,
            before=_plain(before), after=_plain(after),
        )  # fmt: skip


def _rows(
    db: Session, seller: Seller, own: Town, named: Sequence[OtherPrice]
) -> list[tuple[uuid.UUID | None, uuid.UUID | None, OtherPrice]]:
    if len(named) > MOST_PRICES:
        raise ValidationFailed(
            "too_many_delivery_prices", f"Name at most {MOST_PRICES} regions and towns."
        )
    regions = {one.code: one.id for one in db.scalars(select(Region))}
    # A town that staff took off the list stays in the answer of a shop that had named it: the shop
    # can save the rest, and take it out itself. Nobody chooses the town any more.
    had = select(ShopDeliveryPrice.town_id).where(
        ShopDeliveryPrice.seller_id == seller.id, ShopDeliveryPrice.town_id.is_not(None)
    )
    towns = {
        one.code: one.id
        for one in db.scalars(
            select(Town).where(
                Town.code.in_([one.town for one in named if one.town]),
                or_(Town.is_active, Town.id.in_(had)), ~Town.is_other,
            )
        )
    }  # fmt: skip
    out: list[tuple[uuid.UUID | None, uuid.UUID | None, OtherPrice]] = []
    seen = set()
    for one in named:
        if (one.region is None) == (one.town is None):
            raise ValidationFailed("place_unknown", "Name a region or a town from the list.")
        region_id = regions.get(one.region) if one.region else None
        town_id = towns.get(one.town) if one.town else None
        if region_id is None and town_id is None:
            raise ValidationFailed("place_unknown", "Name a region or a town from the list.")
        if town_id == own.id:
            raise ValidationFailed(
                "place_is_own_town", "This is your own town: its price stands above."
            )
        if (region_id, town_id) in seen:
            raise ValidationFailed("place_twice", "A region or a town stands on the list twice.")
        if (one.fee_santim is None) != (one.days is None):
            raise ValidationFailed(
                "delivery_price_missing", "Say who carries it, the price and the days."
            )
        seen.add((region_id, town_id))
        out.append((region_id, town_id, one))
    return out


def answer(db: Session, seller: Seller) -> dict[str, Any]:
    """What the shop said, for its own page, and beside it what its buyers read now: that is not
    the same where a price is above the highest that MarkX allows since staff set it lower."""
    held = _held(db, seller)
    return {**held, "buyers": _as_buyers_read(held), "too_dear": _too_dear(held)}


def for_buyers(db: Session, seller: Seller) -> dict[str, Any]:
    """What its buyers read of it."""
    return _as_buyers_read(_held(db, seller))


def too_dear(db: Session, seller: Seller) -> bool:
    """A price of the shop's is above the highest that MarkX allows, so nothing goes there."""
    return _too_dear(_held(db, seller))


def _too_dear(held: dict[str, Any]) -> bool:
    prices = [one["fee_santim"] for one in (held["own"], held["others"]) if one is not None]
    prices += [one["fee_santim"] or 0 for one in held["prices"]]
    return any(fee > held["max_fee_santim"] for fee in prices)


def _held(db: Session, seller: Seller) -> dict[str, Any]:
    """What the shop said, and what holds because of it."""
    row = db.get(ShopDelivery, seller.id, populate_existing=True)
    prices = db.execute(
        select(ShopDeliveryPrice, Region, Town)
        .outerjoin(Region, Region.id == ShopDeliveryPrice.region_id)
        .outerjoin(Town, Town.id == ShopDeliveryPrice.town_id)
        .where(ShopDeliveryPrice.seller_id == seller.id)
        .order_by(Town.name_en.is_not(None), Region.position, Region.name_en, Town.name_en)
    )
    holds = sends(db, [seller.id])[seller.id]
    town = db.get_one(Town, seller.town_id)
    return {
        "said": row is not None,
        **places.of_shops(db, [seller.id])[seller.id],
        "markx_prices": town.markx_prices,
        "max_fee_santim": settings_store.get_int(db, "delivery.max_fee_santim"),
        "own_town": holds.own_town,
        "own": _price(row.own_carrier, row.own_fee_santim, row.own_days) if row else None,
        "other_towns": holds.other_towns,
        "carrier": row.other_carrier if row else None,
        "others": _price(row.other_carrier, row.other_fee_santim, row.other_days) if row else None,
        "prices": [
            {
                "region": region.code if region is not None else None,
                "town": named.code if named is not None else None,
                "name_am": (region or named).name_am,
                "name_en": (region or named).name_en,
                "fee_santim": price.fee_santim,
                "days": price.days,
                "on_the_list": named is None or named.is_active,
            }
            for price, region, named in prices
        ],
    }


def _as_buyers_read(held: dict[str, Any]) -> dict[str, Any]:
    """The same as its buyers have it: a price above the highest that MarkX allows is no way there
    (`ways`), and a town that is on the list no more is no place."""
    out = {key: held[key] for key in held if key not in ("said", "markx_prices", "max_fee_santim")}
    most = held["max_fee_santim"]
    out["prices"] = [dict(one) for one in held["prices"] if one["on_the_list"]]
    if out["own"] is not None and out["own"]["fee_santim"] > most:
        out["own_town"], out["own"] = "none", None
    if out["others"] is not None and out["others"]["fee_santim"] > most:
        out["other_towns"], out["others"] = "some", None
    if out["other_towns"] == "none":
        out["prices"] = []
    for one in out["prices"]:
        if (one["fee_santim"] or 0) > most:
            one["fee_santim"] = one["days"] = None
    if out["other_towns"] == "some" and all(one["days"] is None for one in out["prices"]):
        out["other_towns"], out["carrier"], out["prices"] = "none", None, []
    return out


def _price(carrier: str | None, fee_santim: int | None, days: int | None) -> dict[str, Any] | None:
    if carrier is None or fee_santim is None or days is None:
        return None
    return {"carrier": carrier, "fee_santim": fee_santim, "days": days}


def _plain(said: dict[str, Any]) -> dict[str, Any]:
    """For the audit log: codes, and no names."""
    return {
        **{key: said[key] for key in ("own_town", "own", "other_towns", "carrier", "others")},
        "prices": [
            {key: one[key] for key in ("region", "town", "fee_santim", "days")}
            for one in said["prices"]
        ],
    }


def place(db: Session, actor: Actor, seller: Seller, code: str, place_name: str | None) -> None:
    """Staff put a shop into the town where it stands. It asked, or it was written down wrongly.
    What the shop says about its deliveries stays; MarkX's prices hold in Addis Ababa only."""
    seller = db.scalars(
        select(Seller).where(Seller.id == seller.id).with_for_update(key_share=True)
    ).one()
    town, typed = places.town_for(db, code, place_name)
    if (town.id, typed) == (seller.town_id, seller.place_name):
        return
    before = places.of_shops(db, [seller.id])[seller.id]
    seller.town_id, seller.place_name = town.id, typed
    db.flush()
    record_by(
        db, actor, "seller.town", "seller", seller.id,
        before={key: before[key] for key in ("town_code", "town_name_en")},
        after={"town_code": town.code, "town_name_en": typed or town.name_en},
    )  # fmt: skip
