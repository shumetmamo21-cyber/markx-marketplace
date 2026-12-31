"""Shops, 500 products and buyers for the crowd, written straight into the rehearsal's database.
Prints, as JSON, what the crowd needs: the products, and for each buyer a session and a place.
Everything is made up. Never for a real server: it refuses one."""

from __future__ import annotations

import json
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from random import Random
from typing import Any

from sqlalchemy import func, select, text

from markx import registry  # noqa: F401
from markx.accounts import service as accounts
from markx.accounts.models import Address, SessionKind, SignInMethod, User
from markx.core.config import get_config
from markx.core.db import session_scope
from markx.delivery.models import DeliveryArea, DeliveryRate, DeliveryZone
from markx.offers.models import Offer
from markx.search import service as search
from markx.sellers.models import Seller, Store
from tests import market

SHOPS, BUYERS = 30, 2_000
# So many products have so few pieces that several people want the last one.
SCARCE, SCARCE_PIECES = 20, 3


def fill() -> dict[str, Any]:
    if get_config().is_real_environment:
        raise SystemExit("this is for the rehearsal only")
    chance = Random(170)  # noqa: S311 (a rehearsal, not a secret)
    now = datetime.now(UTC)
    with session_scope() as db:
        # In a copy that is full already (`play.many`, D-199) these come beside what is there: they are
        # what the crowd orders, and it looks around in all of it.
        full = db.scalar(select(func.count()).select_from(Seller)) or 0
        goods = market.goods()
        # The brands are there already.
        market.fill_shelves(db, [replace(one, brand="") for one in goods] if full else goods)
        first = db.scalar(select(Store.seller_id).where(Store.slug == "pretend-market"))
        for number in range(2, SHOPS + 1):
            shop = Seller(
                kind="individual", legal_name=f"Shop {number}", trade_name=f"Shop {number}",
                contact_phone=f"+2519110{number:05d}", shop_address="Nowhere", verification_level=3,
                status="active", review_state="approved",
            )  # fmt: skip
            db.add(shop)
            db.flush()
            db.add(Store(seller_id=shop.id, slug=f"shop-{number}", name=f"Shop {number}"))
        db.flush()
        shops = [
            first,
            *db.scalars(
                select(Store.seller_id).where(Store.slug.like("shop-%")).order_by(Store.seller_id)
            ),
        ]
        offers = list(
            db.scalars(select(Offer.id).where(Offer.seller_id == first).order_by(Offer.id))
        )
        for at, offer in enumerate(offers):
            db.execute(
                text("update offers set seller_id = :shop where id = :offer"),
                {"shop": shops[at % SHOPS], "offer": offer},
            )
            db.execute(
                text("update inventory set on_hand = :pieces where offer_id = :offer"),
                {"pieces": SCARCE_PIECES if at < SCARCE else 200, "offer": offer},
            )
        zone = DeliveryZone(code="crowd" if full else "bole", name_am="ቦሌ", name_en="Bole")
        db.add(zone)
        db.flush()
        area = DeliveryArea(zone_id=zone.id, name_am="ቦሌ መድኃኔዓለም", name_en="Bole Medhanialem")
        db.add(area)
        db.add(
            DeliveryRate(
                zone_id=zone.id, method="seller_rider", fee_santim=15_000, promised_hours=24
            )
        )
        db.flush()
        people = []
        for number in range(BUYERS):
            buyer = User(
                phone=f"+2519220{number:05d}", name=f"Buyer {number}",
                language="am" if number % 3 else "en", created_at=now - timedelta(days=60),
            )  # fmt: skip
            db.add(buyer)
            db.flush()
            place = Address(
                user_id=buyer.id, recipient_name=buyer.name, phone=buyer.phone,
                delivery_area_id=area.id, landmark="The green gate",
            )  # fmt: skip
            db.add(place)
            token = accounts.start_session(
                db, buyer, kind=SessionKind.CUSTOMER, transport="cookie", ip=None, user_agent=None,
                method=SignInMethod.TELEGRAM,
            )  # fmt: skip
            db.flush()
            people.append(
                {
                    "session": token, "csrf": accounts.csrf_token_for(token),
                    "address": str(place.id), "language": buyer.language,
                }
            )  # fmt: skip
        products = [
            dict(row._mapping)
            for row in db.execute(
                text(
                    "select p.slug, o.id::text as offer, o.price_santim as price, s.slug as shop,"
                    " c.slug as category from offers o join product_variants v on v.id = o.variant_id"
                    " join products p on p.id = v.product_id join stores s on s.seller_id = o.seller_id"
                    " join categories c on c.id = p.category_id where s.slug = 'pretend-market'"
                    " or s.slug like 'shop-%' order by o.id"
                )
            )
        ]
        look = [
            dict(row._mapping)
            for row in db.execute(
                text(
                    "select p.slug, s.slug as shop, c.slug as category from offers o join product_variants v"
                    " on v.id = o.variant_id join products p on p.id = v.product_id join stores s"
                    " on s.seller_id = o.seller_id join categories c on c.id = p.category_id"
                    " where o.status = 'active' and p.status = 'approved' order by md5(o.id::text) limit 5000"
                )
            )
        ] if full else []  # fmt: skip
        mine = search.products_of_offers(db, offers)
        chance.shuffle(people)
    with session_scope() as db:
        if full:
            for one in mine:
                search.rebuild_document(db, one)
        else:
            search.rebuild_all(db)
    return {
        "people": people, "products": products, "scarce": SCARCE, "look": look or products,
        "searches": [one.query for one in market.searches()][:200],
    }  # fmt: skip


if __name__ == "__main__":
    json.dump(fill(), sys.stdout, ensure_ascii=False)
