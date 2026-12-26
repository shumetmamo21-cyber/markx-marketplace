"""A pretend market (D-169): everyday goods and searches that were made up for the test, by
helpers who had not seen MarkX's list of words. Nothing here is real: no shop, no product
and no search of a buyer. What real people type comes from the founder later.

`search_eval/pretend_market/goods.csv`: the goods, a third named only in Amharic and a third only in
English; `kind` and `family` are labels for the test and never reach the search.
`queries*.csv`: what people might type, and every right answer.
"""

from __future__ import annotations

import csv
import runpy
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.catalog.models import (
    Brand,
    Category,
    Product,
    ProductImage,
    ProductTranslation,
    ProductVariant,
)
from markx.offers.models import Inventory, Offer
from markx.search import service
from markx.sellers.models import Seller, Store

FOLDER = Path(__file__).parents[1] / "search_eval" / "pretend_market"


@dataclass(frozen=True, slots=True)
class Good:
    slug: str
    category: str
    name_en: str
    name_am: str
    brand: str
    price_birr: int
    kind: str
    family: str


@dataclass(frozen=True, slots=True)
class Typed:
    query: str
    expected: frozenset[str]
    kind: str
    mistake: bool


def goods(name: str = "goods.csv") -> list[Good]:
    with (FOLDER / name).open(encoding="utf-8", newline="") as file:
        return [
            Good(
                row["slug"], row["category"], row["name_en"].strip(), row["name_am"].strip(),
                row["brand"].strip(), int(row["price_birr"]), row["kind"], row["family"],
            )
            for row in csv.DictReader(file)
        ]  # fmt: skip


def searches(name: str = "queries.csv") -> list[Typed]:
    with (FOLDER / name).open(encoding="utf-8", newline="") as file:
        return [
            Typed(
                row["query"], frozenset(row["expected"].split("|")), row["kind"],
                row["mistake"] == "yes",
            )
            for row in csv.DictReader(file)
        ]  # fmt: skip


def _categories(db: Session) -> None:
    """The ones that MarkX began with: the test database is emptied before each test."""
    for file, seed in (
        ("20261203_0900_seller_listings_and_made_to_order.py", "seed_starter_lists"),
        ("20261203_1500_digital_products.py", "seed_digital_categories"),
    ):
        module = runpy.run_path(str(FOLDER.parents[1] / "migrations" / "versions" / file))
        module[seed](db.connection())


def open_market(db: Session, stock: list[Good], copies: int = 1) -> None:
    """Every good on sale in one pretend shop. `copies`: the same again with a number behind
    the name, for a market of many."""
    _categories(db)
    now = datetime.now(UTC)
    shop = Seller(
        kind="individual", legal_name="Pretend market", trade_name="Pretend market",
        contact_phone="+251911000001", shop_address="Nowhere", verification_level=3,
        status="active", review_state="approved",
    )  # fmt: skip
    db.add(shop)
    db.flush()
    db.add(Store(seller_id=shop.id, slug="pretend-market", name="Pretend market"))
    categories = {slug: id_ for slug, id_ in db.execute(select(Category.slug, Category.id))}
    brands: dict[str, Brand] = {}
    for name in sorted({good.brand for good in stock if good.brand}):
        brands[name] = Brand(slug=f"brand-{len(brands)}", name=name)
        db.add(brands[name])
    db.flush()
    waiting: list[Product] = []
    for number in range(copies):
        for good in stock:
            behind = f" {number}" if number else ""
            product = Product(
                category_id=categories[good.category],
                brand_id=brands[good.brand].id if good.brand else None,
                slug=f"{good.slug}{behind.replace(' ', '-')}", status="draft",
            )  # fmt: skip
            db.add(product)
            db.flush()
            for language, name in (("en", good.name_en), ("am", good.name_am)):
                if name:
                    db.add(
                        ProductTranslation(
                            product_id=product.id, language=language, name=name + behind
                        )
                    )
            version = ProductVariant(product_id=product.id, attribute_key="{}")
            db.add(version)
            db.add(
                ProductImage(
                    product_id=product.id, kind="catalogue", file_key=f"pretend/{uuid.uuid4()}",
                    width=600, height=600, status="ready", source_key=f"pretend/{uuid.uuid4()}",
                    thumb_bytes=1, main_bytes=1, processed_at=now,
                )
            )  # fmt: skip
            db.flush()
            offer = Offer(
                seller_id=shop.id, variant_id=version.id, condition="new",
                price_santim=good.price_birr * 100 + number, delivers_by_seller_rider=True,
                price_confirmed_at=now, stock_confirmed_at=now,
            )  # fmt: skip
            db.add(offer)
            db.flush()
            db.add(Inventory(offer_id=offer.id, on_hand=10, reserved=0))
            waiting.append(product)
    db.flush()
    for product in waiting:
        product.status = "approved"
    db.flush()
    db.commit()
    service.rebuild_all(db)
    db.commit()
