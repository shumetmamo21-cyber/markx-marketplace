"""Put many made-up products on sale in a LOCAL database, for the journeys and the pictures of the
pages: one page looks right with five products and may not with five hundred (D-179).

    cd apps/api && uv run python -m scripts.seed_market 60 [--photos FOLDER]

It writes straight into the database, unlike `seed_demo`: the goods of the pretend market (D-169),
in six shops, some of them with stars, some sold out. Each has a drawn photo, or one of the
folder's (`phones.png` for the category "phones"; `any.png` for the rest). ALL OF IT IS MADE UP. It
refuses to run unless MARKX_ENV is `local`.
"""

from __future__ import annotations

import argparse
import io
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from random import Random
from typing import Any

from PIL import Image, ImageDraw
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from markx import registry  # noqa: F401
from markx.catalog.models import (
    Category,
    Product,
    ProductImage,
    ProductTranslation,
    ProductVariant,
)
from markx.core.config import get_config
from markx.core.db import session_scope
from markx.core.images import RenderedImage, render_webp
from markx.core.storage import get_public_storage
from markx.images.service import (
    MAIN_MAX_BYTES,
    MAIN_SIDE,
    THUMB_MAX_BYTES,
    THUMB_SIDE,
    main_key,
    thumb_key,
)
from markx.offers.models import Inventory, Offer
from markx.search import service as search
from markx.sellers.models import Seller, Store
from markx.trust.models import RatingSummary
from tests import market

SHOPS = (
    ("Merkato Everyday", 3), ("Shiro Meda Crafts", 2), ("Mexico Fashion", 2), ("Gurd Shola Home", 2),
    ("Bole Electronics and Household Goods", 1), ("Piassa Books", 2),
)  # fmt: skip
COLOURS = ((17, 105, 78), (30, 80, 160), (184, 100, 40), (150, 60, 70), (60, 70, 90), (90, 60, 130))


class Photos:
    """The two sizes of each picture, made once."""

    def __init__(self, folder: Path | None) -> None:
        self.folder = folder
        self.made: dict[str, tuple[RenderedImage, RenderedImage]] = {}

    def of(self, category: str) -> tuple[RenderedImage, RenderedImage]:
        if category not in self.made:
            picture = self._picture(category)
            self.made[category] = (
                render_webp(picture, longest_side=THUMB_SIDE, max_bytes=THUMB_MAX_BYTES),
                render_webp(picture, longest_side=MAIN_SIDE, max_bytes=MAIN_MAX_BYTES),
            )
        return self.made[category]

    def _picture(self, category: str) -> Image.Image:
        if self.folder is not None:
            for name in (category, "any"):
                if (self.folder / f"{name}.png").exists():
                    data = (self.folder / f"{name}.png").read_bytes()
                    return Image.open(io.BytesIO(data)).convert("RGB")
        number = sum(category.encode())
        picture = Image.new("RGB", (800, 800), (255, 255, 255))
        draw = ImageDraw.Draw(picture)
        colour = COLOURS[number % len(COLOURS)]
        box = (180, 180, 620, 620) if number % 3 else (120, 260, 680, 560)
        if number % 2:
            draw.rounded_rectangle(box, radius=60, fill=colour)
        else:
            draw.ellipse(box, fill=colour)
        draw.ellipse((360, 360, 440, 440), fill=(231, 244, 238))
        return picture


def _stars(subject: str, who: uuid.UUID, count: int, chance: Random) -> RatingSummary:
    """So many reviews of three, four and five stars."""
    five = chance.randint(count // 2, count)
    four = chance.randint(0, count - five)
    three = count - five - four
    return RatingSummary(
        subject_type=subject, subject_id=who, review_count=count,
        rating_sum=5 * five + 4 * four + 3 * three, count_5=five, count_4=four, count_3=three,
    )  # fmt: skip


def _shops(db: Session, chance: Random) -> list[Seller]:
    before = db.scalar(select(func.count()).select_from(Seller)) or 0
    shops = []
    for number, (name, level) in enumerate(SHOPS):
        shop = Seller(
            kind="business", legal_name=f"Demo {name} PLC", trade_name=name,
            tin=f"{80_000_000 + before * 100 + number:010d}", licence_number=f"AA/14/2/{number}/2018",
            contact_phone=f"+2519110{before:02d}{number:03d}", shop_address="Made up, nowhere",
            verification_level=level, status="active", review_state="approved",
        )  # fmt: skip
        db.add(shop)
        db.flush()
        slug = f"{name.lower().replace(' ', '-')}-{before}"
        db.add(Store(seller_id=shop.id, slug=slug, name=name))
        if number < 4:
            db.add(_stars("seller", shop.id, 10, chance))
        shops.append(shop)
    db.flush()
    return shops


def fill(db: Session, how_many: int, photos: Photos) -> None:
    chance = Random(how_many)  # noqa: S311 (made-up goods, not a secret)
    now = datetime.now(UTC)
    public = get_public_storage()
    shops = _shops(db, chance)
    categories: dict[str, Any] = dict(db.execute(select(Category.slug, Category.id)).all())
    taken = set(db.scalars(select(Product.slug)))
    stock = [good for good in market.goods() if good.slug not in taken]
    chance.shuffle(stock)
    waiting = []
    for number, good in enumerate(stock[:how_many]):
        product = Product(
            category_id=categories.get(good.category, categories["other"]), slug=good.slug,
            status="draft",
        )  # fmt: skip
        db.add(product)
        db.flush()
        for language, name in (("en", good.name_en), ("am", good.name_am)):
            if name:
                db.add(ProductTranslation(product_id=product.id, language=language, name=name))
        version = ProductVariant(product_id=product.id, attribute_key="{}")
        picture = ProductImage(
            product_id=product.id, kind="catalogue", file_key=f"products/{uuid.uuid4()}",
            source_key=f"products/{uuid.uuid4()}", width=800, height=800, status="ready",
            processed_at=now,
        )  # fmt: skip
        thumb, main = photos.of(good.category)
        picture.thumb_bytes, picture.main_bytes = len(thumb.data), len(main.data)
        db.add_all([version, picture])
        db.flush()
        public.put(thumb_key(picture), thumb.data, "image/webp")
        public.put(main_key(picture), main.data, "image/webp")
        # A third of them in two or three shops, each a little dearer than the one before.
        sold_by = chance.sample(range(len(shops)), k=1 if number % 3 else chance.randint(2, 3))
        for dearer, shop in enumerate(sold_by):
            offer = Offer(
                seller_id=shops[shop].id, variant_id=version.id, condition="new",
                price_santim=round(good.price_birr * (1 + 0.04 * dearer)) * 100,
                delivers_by_seller_rider=True, offers_shop_collection=True, warranty_months=12,
                price_confirmed_at=now - timedelta(hours=chance.randint(1, 60)),
                stock_confirmed_at=now, created_at=now - timedelta(minutes=number),
            )  # fmt: skip
            db.add(offer)
            db.flush()
            db.add(Inventory(offer_id=offer.id, on_hand=0 if number % 20 == 19 else 10, reserved=0))
        if number % 5 < 2:
            db.add(_stars("product", product.id, chance.randint(2, 40), chance))
        waiting.append(product)
    db.flush()
    for product in waiting:
        product.status = "approved"


def main() -> int:
    config = get_config()
    if config.env != "local":
        sys.stderr.write(
            f"Refusing: MARKX_ENV is {config.env!r}; made-up goods are for local only.\n"
        )
        return 2
    asked = argparse.ArgumentParser(description="Made-up products for a LOCAL database.")
    asked.add_argument("how_many", type=int)
    asked.add_argument("--photos", type=Path)
    given = asked.parse_args()
    with session_scope() as db:
        fill(db, given.how_many, Photos(given.photos))
    with session_scope() as db:
        search.rebuild_all(db)
    sys.stdout.write(f"{given.how_many} made-up products are on sale (local only).\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
