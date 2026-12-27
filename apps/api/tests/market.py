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

from sqlalchemy import select, text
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


def open_market(db: Session, stock: list[Good]) -> None:
    """Every good on sale in one pretend shop."""
    _categories(db)
    fill_shelves(db, stock)
    db.commit()
    service.rebuild_all(db)
    db.commit()


def fill_shelves(db: Session, stock: list[Good]) -> None:
    """The shop and its goods, where the categories are there already."""
    now = datetime.now(UTC)
    shop = Seller(
        kind="individual", legal_name="Pretend market", trade_name="Pretend market",
        contact_phone="+251911000001", shop_address="Nowhere", verification_level=3,
        status="active", review_state="approved",
    )  # fmt: skip
    db.add(shop)
    db.flush()
    db.add(Store(seller_id=shop.id, slug="pretend-market", name="Pretend market"))
    categories = dict(db.execute(select(Category.slug, Category.id)).all())
    brands: dict[str, Brand] = {}
    for name in sorted({good.brand for good in stock if good.brand}):
        brands[name] = Brand(slug=f"brand-{len(brands)}", name=name)
        db.add(brands[name])
    db.flush()
    waiting: list[Product] = []
    for good in stock:
        product = Product(
            category_id=categories[good.category],
            brand_id=brands[good.brand].id if good.brand else None,
            slug=good.slug, status="draft",
        )  # fmt: skip
        db.add(product)
        db.flush()
        for language, name in (("en", good.name_en), ("am", good.name_am)):
            if name:
                db.add(ProductTranslation(product_id=product.id, language=language, name=name))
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
            price_santim=good.price_birr * 100, delivers_by_seller_rider=True,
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


def many(db: Session, copies: int) -> None:
    """The same market so many times over, each copy a product of its own: how fast a search is
    among many. By the database itself, which takes seconds for thousands."""

    def key(of: str, what: str = "") -> str:
        return f"md5({of}::text || :n || '{what}')::uuid"

    first = "slug !~ '-copy-[0-9]+$'"
    # The filling is not what is measured. The database knows nothing yet of tables that were just
    # filled, and may choose a way that takes longer than the site's own limit for one statement.
    db.execute(text("set local statement_timeout = 0"))
    db.execute(text("set local enable_nestloop = off"))
    for number in range(1, copies):
        for statement in (
            f"insert into products (id, category_id, brand_id, slug, status) select {key('id')},"
            f" category_id, brand_id, slug || '-copy-' || :n, 'draft' from products where {first}",
            f"insert into product_translations (product_id, language, name) select {key('p.id')},"
            f" t.language, t.name || ' ' || :n from product_translations t"
            f" join products p on p.id = t.product_id where {first}",
            f"insert into product_variants (id, product_id, attribute_key) select"
            f" {key('id', 'v')}, {key('id')}, '{{}}' from products where {first}",
            f"insert into product_images (id, product_id, kind, file_key, width, height, status,"
            f" source_key, thumb_bytes, main_bytes, processed_at) select {key('p.id', 'i')},"
            f" {key('p.id')}, i.kind, i.file_key || :n, i.width, i.height, i.status,"
            f" i.source_key || :n, 1, 1, i.processed_at from product_images i"
            f" join products p on p.id = i.product_id where {first}",
            "update products set status = 'approved' where slug like '%-copy-' || :n",
            f"insert into offers (id, seller_id, variant_id, condition, price_santim,"
            f" delivers_by_seller_rider, price_confirmed_at, stock_confirmed_at)"
            f" select {key('p.id', 'o')}, o.seller_id, {key('p.id', 'v')}, o.condition,"
            f" o.price_santim + cast(:n as integer), true, o.price_confirmed_at,"
            f" o.stock_confirmed_at from offers o join product_variants v on v.id = o.variant_id"
            f" join products p on p.id = v.product_id where {first}",
            f"insert into inventory (offer_id, on_hand, reserved) select {key('id', 'o')}, 10, 0"
            f" from products where {first}",
            f"insert into search_documents (product_id, search_text, tsv, skeleton_keys, kinds,"
            f" category_id, category_path, brand_id, facets, min_price_santim, offer_count,"
            f" seller_count, in_stock, best_seller_level, freshest_price_at, popularity)"
            f" select {key('p.id')}, d.search_text, d.tsv, d.skeleton_keys, d.kinds,"
            f" d.category_id, d.category_path, d.brand_id, d.facets, d.min_price_santim, 1, 1,"
            f" true, d.best_seller_level, d.freshest_price_at, 0 from search_documents d"
            f" join products p on p.id = d.product_id where {first}",
        ):
            db.execute(text(statement), {"n": str(number)})
    db.commit()
