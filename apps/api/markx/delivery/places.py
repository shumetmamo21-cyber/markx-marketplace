"""The regions and towns of Ethiopia (D-180): the list for whoever types a name, a town that is not
on it, and what staff add and correct.

Whoever does not find the town chooses its region and types the name. Their zone is then "Another
place in …" of that region, and the name stands beside it (`addresses.place_name`,
`sellers.place_name`, and the order's own copy). Staff read the names that were typed; when they put
such a town on the list, the addresses and the shops that typed it stand in it from then on. An order
keeps what was written when it was placed.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from markx.accounts.models import Address
from markx.audit.service import Actor, record_by
from markx.core.errors import Conflict, NotFound, ValidationFailed
from markx.core.ethiopic import normalize_text
from markx.core.ids import uuid7
from markx.delivery.models import DeliveryArea, DeliveryZone, Region, Town
from markx.orders.models import Order
from markx.sellers.models import Seller, SellerStatus

OTHER_EN, OTHER_AM = "Another place in {}", "ሌላ ቦታ በ{}"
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


def _one_line(name: str) -> str:
    return " ".join(name.split())


def typed_name(town: Town, name: str | None) -> str | None:
    """The name beside "another place": needed there, and nowhere else."""
    if not town.is_other:
        return None
    typed = _one_line(name or "")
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


# -- staff ---------------------------------------------------------------------------------------


def _snapshot(town: Town, region: Region) -> dict[str, Any]:
    return {
        "name_am": town.name_am,
        "name_en": town.name_en,
        "other_names": town.other_names,
        "region": region.code,
        "is_active": town.is_active,
    }


def _row(town: Town, region: Region) -> dict[str, Any]:
    return {"id": town.id, "code": town.code, **_snapshot(town, region)}


def _region(db: Session, code: str) -> Region:
    region = db.scalar(select(Region).where(Region.code == code))
    if region is None:
        raise ValidationFailed("region_unknown", "Choose a region from the list.")
    return region


def for_staff(db: Session) -> dict[str, Any]:
    rows = db.execute(
        select(Town, Region)
        .join(Region, Region.id == Town.region_id)
        .where(~Town.is_other)
        .order_by(Region.position, Town.name_en)
    )
    return {
        "regions": [
            {"code": region.code, "name_am": region.name_am, "name_en": region.name_en}
            for region in db.scalars(select(Region).order_by(Region.position, Region.name_en))
        ],
        "towns": [_row(town, region) for town, region in rows],
        "typed": _typed(db),
    }


def _key(name: str) -> str:
    return normalize_text(name)


def _typed(db: Session) -> list[dict[str, Any]]:
    """The names that somebody typed because the list does not have them, the most frequent
    first."""
    found: dict[tuple[str, str], dict[str, Any]] = {}

    def add(what: str, rows: Any) -> None:
        for region, name, count in rows:
            one = found.setdefault(
                (region, _key(name)),
                {"region": region, "name": name, "addresses": 0, "shops": 0, "orders": 0},
            )
            one[what] += count

    add(
        "addresses",
        db.execute(
            select(Region.code, Address.place_name, func.count())
            .join(DeliveryArea, DeliveryArea.id == Address.delivery_area_id)
            .join(DeliveryZone, DeliveryZone.id == DeliveryArea.zone_id)
            .join(Town, Town.id == DeliveryZone.town_id)
            .join(Region, Region.id == Town.region_id)
            .where(Address.place_name.is_not(None), Address.archived_at.is_(None))
            .group_by(Region.code, Address.place_name)
        ),
    )
    add(
        "shops",
        db.execute(
            select(Region.code, Seller.place_name, func.count())
            .join(Town, Town.id == Seller.town_id)
            .join(Region, Region.id == Town.region_id)
            .where(Seller.place_name.is_not(None), Seller.status != SellerStatus.CLOSED)
            .group_by(Region.code, Seller.place_name)
        ),
    )
    typed_at_order = Order.address_snapshot["place_name"].astext
    add(
        "orders",
        db.execute(
            select(Region.code, typed_at_order, func.count())
            .join(DeliveryZone, DeliveryZone.id == Order.delivery_zone_id)
            .join(Town, Town.id == DeliveryZone.town_id)
            .join(Region, Region.id == Town.region_id)
            .where(Town.is_other, typed_at_order.is_not(None))
            .group_by(Region.code, typed_at_order)
        ),
    )
    listed = {
        (region, _key(name))
        for region, *names in db.execute(
            select(Region.code, Town.name_am, Town.name_en).join(
                Region, Region.id == Town.region_id
            )
        )
        for name in names
    }
    # An order keeps the name also when the town is on the list by now.
    waiting = [
        one for key, one in found.items() if key not in listed or one["addresses"] or one["shops"]
    ]
    return sorted(
        waiting, key=lambda one: (-one["addresses"] - one["shops"] - one["orders"], one["name"])
    )


def _free_code(db: Session, name_en: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", name_en.lower()).strip("_")[:32]
    if not base or not base[0].isalpha():
        base = f"town_{base}".rstrip("_")
    taken = set(db.scalars(select(Town.code))) | set(db.scalars(select(DeliveryZone.code)))
    code, number = base, 2
    while code in taken:
        code, number = f"{base}_{number}", number + 1
    return code


def _refuse_twice(db: Session, region: Region, names: Sequence[str], but: uuid.UUID | None) -> None:
    wanted = {_key(name) for name in names}
    for town in db.scalars(select(Town).where(Town.region_id == region.id)):
        if town.id != but and wanted & {_key(town.name_am), _key(town.name_en)}:
            raise Conflict(
                "town_exists", f"{town.name_en} is on the list of {region.name_en} already.",
                details={"code": town.code},
            )  # fmt: skip


def _others(names: str) -> str:
    return "; ".join(one for name in re.split(r"[;,\n]", names) if (one := _one_line(name)))


def add_town(
    db: Session, actor: Actor, *, region_code: str, name_am: str, name_en: str,
    other_names: str = "",
) -> dict[str, Any]:  # fmt: skip
    """A town that the list does not have. Who typed its name before stands in it from now on."""
    region = _region(db, region_code)
    # One at a time: two of staff may read the same typed name.
    db.execute(select(Region.id).where(Region.id == region.id).with_for_update())
    name_am, name_en, other_names = _one_line(name_am), _one_line(name_en), _others(other_names)
    _refuse_twice(db, region, (name_am, name_en), None)
    town = Town(
        id=uuid7(), region_id=region.id, code=_free_code(db, name_en), name_am=name_am,
        name_en=name_en, other_names=other_names,
    )  # fmt: skip
    db.add(town)
    db.flush()
    zone = DeliveryZone(
        id=uuid7(), code=town.code, name_am=name_am, name_en=name_en, city=name_en, town_id=town.id
    )
    db.add(zone)
    db.flush()
    area = DeliveryArea(id=uuid7(), zone_id=zone.id, name_am=name_am, name_en=name_en)
    db.add(area)
    db.flush()
    moved = _take_in(db, town, region, area)
    record_by(db, actor, "town.create", "town", town.id, after={**_snapshot(town, region), **moved})
    return {**_row(town, region), **moved}


def _take_in(db: Session, town: Town, region: Region, area: DeliveryArea) -> dict[str, int]:
    """The addresses and the shops of this region whose typed name is the town's."""
    names = {_key(name) for name in (town.name_am, town.name_en, *town.other_names.split(";"))}
    names.discard("")
    elsewhere = select(Town.id).where(Town.region_id == region.id, Town.is_other)
    addresses = [
        one.id
        for one in db.execute(
            select(Address.id, Address.place_name)
            .join(DeliveryArea, DeliveryArea.id == Address.delivery_area_id)
            .join(DeliveryZone, DeliveryZone.id == DeliveryArea.zone_id)
            .where(DeliveryZone.town_id.in_(elsewhere), Address.place_name.is_not(None))
        )
        if _key(one.place_name) in names
    ]
    shops = [
        one.id
        for one in db.execute(
            select(Seller.id, Seller.place_name).where(
                Seller.town_id.in_(elsewhere), Seller.place_name.is_not(None)
            )
        )
        if _key(one.place_name) in names
    ]
    db.execute(
        update(Address)
        .where(Address.id.in_(addresses))
        .values(delivery_area_id=area.id, place_name=None)
    )
    db.execute(update(Seller).where(Seller.id.in_(shops)).values(town_id=town.id, place_name=None))
    return {"addresses": len(addresses), "shops": len(shops)}


def change_town(
    db: Session,
    actor: Actor,
    town_id: uuid.UUID,
    *,
    region_code: str | None = None,
    name_am: str | None = None,
    name_en: str | None = None,
    other_names: str | None = None,
    is_active: bool | None = None,
) -> dict[str, Any]:
    """Its names, its region, or off the list. Its zone and its area follow. The neighbourhoods and
    prices of Addis Ababa are on their own page."""
    town = db.scalar(select(Town).where(Town.id == town_id).with_for_update(key_share=True))
    if town is None or town.is_other:
        raise NotFound("town_not_found", "That town was not found.")
    if town.markx_prices and is_active is False:
        raise Conflict("town_has_prices", "Addis Ababa stays on the list.")
    before_region = db.get_one(Region, town.region_id)
    before = _snapshot(town, before_region)
    region = _region(db, region_code) if region_code is not None else before_region
    if name_am is not None:
        town.name_am = _one_line(name_am)
    if name_en is not None:
        town.name_en = _one_line(name_en)
    _refuse_twice(db, region, (town.name_am, town.name_en), town.id)
    town.region_id = region.id
    if other_names is not None:
        town.other_names = _others(other_names)
    if is_active is not None:
        town.is_active = is_active
    db.flush()
    if not town.markx_prices:
        zones = select(DeliveryZone.id).where(DeliveryZone.town_id == town.id)
        names = {"name_am": town.name_am, "name_en": town.name_en}
        db.execute(update(DeliveryArea).where(DeliveryArea.zone_id.in_(zones)).values(**names))
        db.execute(
            update(DeliveryZone)
            .where(DeliveryZone.town_id == town.id)
            .values(**names, city=town.name_en, is_active=town.is_active)
        )
    record_by(
        db, actor, "town.update", "town", town.id, before=before, after=_snapshot(town, region)
    )
    return _row(town, region)


def change_region(
    db: Session, actor: Actor, code: str, *, name_am: str, name_en: str
) -> dict[str, Any]:
    region = _region(db, code)
    before = {"name_am": region.name_am, "name_en": region.name_en}
    region.name_am, region.name_en = _one_line(name_am), _one_line(name_en)
    after = {"name_am": region.name_am, "name_en": region.name_en}
    names = {"name_am": OTHER_AM.format(region.name_am), "name_en": OTHER_EN.format(region.name_en)}
    other = select(Town.id).where(Town.region_id == region.id, Town.is_other).scalar_subquery()
    zones = select(DeliveryZone.id).where(DeliveryZone.town_id == other)
    db.execute(update(Town).where(Town.id == other).values(**names))
    db.execute(update(DeliveryArea).where(DeliveryArea.zone_id.in_(zones)).values(**names))
    db.execute(update(DeliveryZone).where(DeliveryZone.town_id == other).values(**names))
    db.flush()
    record_by(db, actor, "region.update", "region", region.id, before=before, after=after)
    return {"code": region.code, **after}
