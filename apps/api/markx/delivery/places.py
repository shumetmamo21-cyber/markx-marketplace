"""The regions and towns of Ethiopia (D-180): the list for whoever types a name, and a town that is not
on it. What staff add and correct is in `places_desk.py`.

Whoever does not find the town chooses its region and types the name. Their zone is then "Another
place in …" of that region, and the name stands beside it (`addresses.place_name`,
`sellers.place_name`, and the order's own copy). Staff read the names that were typed; when they put
such a town on the list, the addresses and the shops that typed it stand in it from then on. An order
keeps what was written when it was placed.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.core.errors import ValidationFailed
from markx.delivery.models import DeliveryArea, DeliveryZone, Region, Town
from markx.sellers.models import Seller

NAME_MAX = 80


def everywhere(db: Session) -> dict[str, Any]:
    """The list for the field "Where to?": the regions, and every place that can be chosen, each
    with its zone and area. In Addis Ababa these are its neighbourhoods."""
    regions = list(db.scalars(select(Region).order_by(Region.position, Region.name_en)))
    codes = {region.id: region.code for region in regions}
    rows = db.execute(
        select(Town, DeliveryZone, DeliveryArea)
        .join(DeliveryZone, DeliveryZone.town_id == Town.id)
        .join(DeliveryArea, DeliveryArea.zone_id == DeliveryZone.id)
        .where(Town.is_active, DeliveryZone.is_active, DeliveryArea.is_active)
        .order_by(
            Town.markx_prices.desc(), DeliveryZone.position, DeliveryArea.position,
            DeliveryArea.name_en, DeliveryArea.id,
        )
    )  # fmt: skip
    return {
        "regions": [
            {"code": region.code, "name_am": region.name_am, "name_en": region.name_en}
            for region in regions
        ],
        "places": [
            {
                "zone": zone.code,
                "area_id": area.id,
                "region": codes[town.region_id],
                "name_am": area.name_am,
                "name_en": area.name_en,
                "others": town.other_names if not town.markx_prices else "",
                # A neighbourhood: of which town.
                "in_am": town.name_am if town.markx_prices else None,
                "in_en": town.name_en if town.markx_prices else None,
                "is_other": town.is_other,
            }
            for town, zone, area in rows
        ],
    }


def towns(db: Session) -> dict[str, Any]:
    """Where a shop can stand: the regions and the towns, with "another place" of each region."""
    regions = list(db.scalars(select(Region).order_by(Region.position, Region.name_en)))
    codes = {region.id: region.code for region in regions}
    return {
        "regions": [
            {"code": region.code, "name_am": region.name_am, "name_en": region.name_en}
            for region in regions
        ],
        "towns": [
            {
                "code": town.code,
                "region": codes[town.region_id],
                "name_am": town.name_am,
                "name_en": town.name_en,
                "others": town.other_names,
                "is_other": town.is_other,
                "markx_prices": town.markx_prices,
            }
            for town in db.scalars(
                select(Town).where(Town.is_active).order_by(Town.markx_prices.desc(), Town.name_en)
            )
        ],
    }


def one_line(name: str) -> str:
    return " ".join(name.split())


def typed_name(town: Town, name: str | None) -> str | None:
    """The name beside "another place": needed there, and nowhere else."""
    if not town.is_other:
        return None
    typed = one_line(name or "")
    if len(typed) < 2:
        raise ValidationFailed("place_name_required", "Write the name of the town or the village.")
    return typed[:NAME_MAX]


def area_for(
    db: Session, area_id: uuid.UUID, place_name: str | None
) -> tuple[DeliveryArea, str | None]:
    """The area of an address, and the typed name of a town that is not on the list."""
    found = db.execute(
        select(DeliveryArea, DeliveryZone, Town)
        .join(DeliveryZone, DeliveryZone.id == DeliveryArea.zone_id)
        .join(Town, Town.id == DeliveryZone.town_id)
        .where(DeliveryArea.id == area_id)
    ).first()
    if found is None or not found[0].is_active or not found[1].is_active:
        raise ValidationFailed("area_unknown", "Choose an area from the list.")
    return found[0], typed_name(found[2], place_name)


def town_for(db: Session, code: str, place_name: str | None) -> tuple[Town, str | None]:
    """Where a shop stands."""
    town = db.scalar(select(Town).where(Town.code == code, Town.is_active))
    if town is None:
        raise ValidationFailed("town_unknown", "Choose a town from the list.")
    return town, typed_name(town, place_name)


def where(town: Town, region: Region, place_name: str | None) -> dict[str, Any]:
    """A town in words, for a page: its name, or the one that was typed."""
    return {
        "town_code": town.code,
        "town_name_am": place_name or town.name_am,
        "town_name_en": place_name or town.name_en,
        "region_name_am": region.name_am,
        "region_name_en": region.name_en,
    }


def of_shops(db: Session, seller_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, dict[str, Any]]:
    if not seller_ids:
        return {}
    return {
        seller_id: where(town, region, place_name)
        for seller_id, place_name, town, region in db.execute(
            select(Seller.id, Seller.place_name, Town, Region)
            .join(Town, Town.id == Seller.town_id)
            .join(Region, Region.id == Town.region_id)
            .where(Seller.id.in_(seller_ids))
        )
    }
