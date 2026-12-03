"""Sellers sell anything legal (D-114, the founder's request, part 2).

A seller's **own listing**: a product owned by one shop (`products.owner_seller_id`,
in the schema since the first migration and switched on now), with that
shop's single offer. It is ordered, cancelled, reviewed and reported exactly
like any offer. This migration adds:

* `products.handmade`: the shop says the item is handmade.
* `ck_products_listing_is_not_a_proposal`: a shop's own listing is never a
  suggestion for the shared catalogue too.
* `offers.made_to_order_days` (1 to 90): the item is made after the order,
  in about this many days; such an offer needs no stock count.
* `cart_items.note` and `order_items.buyer_note` (1 to 300 characters): what
  the buyer wants made (size, colour, text), kept on the order line as it was
  written; `order_items.made_to_order_days`, copied with it.
* `seller_orders.ready_by`: the date the shop promises, given when it
  confirms an order with something made to order; only on a confirmed part.

And two starting lists, added only where missing (nothing existing is
changed or deleted; staff edit both afterwards, as before):

* a broad marketplace category tree (electronics with its phones, fashion,
  home, beauty, vehicles and parts, and more; PROVISIONAL P-114-1). A
  category whose slug already exists is kept as it is, so the existing phone
  categories and products stay exactly where they are;
* the obvious banned words for the restricted-goods check (weapons, drugs,
  counterfeits, stolen goods, pirated software, adult content, protected
  wildlife; PROVISIONAL P-114-3), each a whole word or phrase, stored
  normalised the way `markx.core.ethiopic.normalize_text` normalises (a test
  checks that the two agree).

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-03 09:00:00+00:00
"""

import os
import time
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (slug, parent slug, position, English name, Amharic name). Parents first.
STARTER_CATEGORIES: tuple[tuple[str, str | None, int, str, str], ...] = (
    ("electronics", None, 10, "Electronics", "ኤሌክትሮኒክስ"),
    ("phones", "electronics", 10, "Phones", "ስልኮች"),
    ("computers", "electronics", 20, "Computers and laptops", "ኮምፒውተሮችና ላፕቶፖች"),
    ("tv-and-audio", "electronics", 30, "TV and audio", "ቴሌቪዥንና ድምፅ"),
    ("electronics-accessories", "electronics", 40, "Accessories", "መለዋወጫዎች"),
    ("fashion", None, 20, "Fashion", "ፋሽን"),
    ("clothing", "fashion", 10, "Clothing", "አልባሳት"),
    ("shoes", "fashion", 20, "Shoes", "ጫማዎች"),
    ("bags-and-jewellery", "fashion", 30, "Bags and jewellery", "ቦርሳዎችና ጌጣጌጦች"),
    ("traditional-clothing", "fashion", 40, "Traditional clothing", "የባህል አልባሳት"),
    ("home", None, 30, "Home and kitchen", "ቤትና ማእድ ቤት"),
    ("furniture", "home", 10, "Furniture", "የቤት ዕቃዎች"),
    ("kitchen", "home", 20, "Kitchen", "የማእድ ቤት ዕቃዎች"),
    ("home-decor", "home", 30, "Home decor", "የቤት ማስዋቢያ"),
    ("beauty", None, 40, "Beauty and personal care", "ውበትና የግል እንክብካቤ"),
    ("skin-and-hair-care", "beauty", 10, "Skin and hair care", "የቆዳና የፀጉር እንክብካቤ"),
    ("perfume", "beauty", 20, "Perfume", "ሽቶዎች"),
    ("vehicles-and-parts", None, 50, "Vehicles and parts", "ተሽከርካሪዎችና መለዋወጫዎች"),
    ("car-parts", "vehicles-and-parts", 10, "Car parts", "የመኪና መለዋወጫዎች"),
    (
        "motorbikes-and-bicycles", "vehicles-and-parts", 20, "Motorbikes and bicycles",
        "ሞተር ሳይክሎችና ብስክሌቶች",
    ),
    ("handmade-and-crafts", None, 60, "Handmade and crafts", "በእጅ የተሠሩ ዕቃዎች"),
    ("books-and-stationery", None, 70, "Books and stationery", "መጻሕፍትና የጽሕፈት መሣሪያዎች"),
    ("sports-and-outdoors", None, 80, "Sports and outdoors", "ስፖርትና የውጭ እንቅስቃሴ"),
    ("baby-and-kids", None, 90, "Baby and kids", "ሕፃናትና ልጆች"),
    ("other", None, 100, "Other", "ሌሎች"),
)  # fmt: skip

# (term as shown to staff, normalised form, reason). Whole words or phrases
# only, chosen so that ordinary goods are not caught ("ivory" alone is a
# colour, "cracked" a used phone's screen): PROVISIONAL P-114-3.
STARTER_BANNED_TERMS: tuple[tuple[str, str, str], ...] = (
    ("pistol", "pistol", "weapons"),
    ("handgun", "handgun", "weapons"),
    ("rifle", "rifle", "weapons"),
    ("shotgun", "shotgun", "weapons"),
    ("firearm", "firearm", "weapons"),
    ("firearms", "firearms", "weapons"),
    ("ammunition", "ammunition", "weapons"),
    ("AK-47", "ak 47", "weapons"),
    ("kalashnikov", "kalashnikov", "weapons"),
    ("grenade", "grenade", "weapons"),
    ("detonator", "detonator", "weapons"),
    ("explosives", "explosives", "weapons"),
    ("ሽጉጥ", "ሽጉጥ", "weapons"),
    ("ጠመንጃ", "ጠመንጃ", "weapons"),
    ("ጥይት", "ጥይት", "weapons"),
    ("ቦምብ", "ቦምብ", "weapons"),
    ("cocaine", "cocaine", "drugs"),
    ("heroin", "heroin", "drugs"),
    ("methamphetamine", "methamphetamine", "drugs"),
    ("marijuana", "marijuana", "drugs"),
    ("cannabis", "cannabis", "drugs"),
    ("hashish", "hashish", "drugs"),
    ("mdma", "mdma", "drugs"),
    ("ኮኬይን", "ኮኬይን", "drugs"),
    ("ሄሮይን", "ሄሮይን", "drugs"),
    ("ማሪዋና", "ማሪዋና", "drugs"),
    ("ሀሺሽ", "ሀሺሽ", "drugs"),
    ("counterfeit", "counterfeit", "counterfeit"),
    ("fake passport", "fake passport", "counterfeit"),
    ("fake id", "fake id", "counterfeit"),
    ("forged", "forged", "counterfeit"),
    ("stolen", "stolen", "stolen"),
    ("የተሰረቀ", "የተሰረቀ", "stolen"),
    ("pirated", "pirated", "pirated software"),
    ("cracked software", "cracked software", "pirated software"),
    ("keygen", "keygen", "pirated software"),
    ("warez", "warez", "pirated software"),
    ("porn", "porn", "adult content"),
    ("pornography", "pornography", "adult content"),
    ("pornographic", "pornographic", "adult content"),
    ("የወሲብ ፊልም", "የወሲብ ፊልም", "adult content"),
    ("elephant ivory", "elephant ivory", "protected wildlife"),
    ("elephant tusk", "elephant tusk", "protected wildlife"),
    ("rhino horn", "rhino horn", "protected wildlife"),
    ("leopard skin", "leopard skin", "protected wildlife"),
    ("lion skin", "lion skin", "protected wildlife"),
    ("pangolin", "pangolin", "protected wildlife"),
    ("የዝሆን ጥርስ", "የዝሆን ጥርስ", "protected wildlife"),
    ("የነብር ቆዳ", "የነብር ቆዳ", "protected wildlife"),
)


def _uuid7() -> uuid.UUID:
    """A time-ordered id, as `markx.core.ids.uuid7` makes (RFC 9562, v7)."""
    millis = time.time_ns() // 1_000_000
    value = (millis & ((1 << 48) - 1)) << 80
    value |= int.from_bytes(os.urandom(10), "big") & ((1 << 80) - 1)
    value = (value & ~(0xF << 76)) | (0x7 << 76)  # version 7
    value = (value & ~(0x3 << 62)) | (0x2 << 62)  # the RFC's variant
    return uuid.UUID(int=value)


def seed_starter_lists(connection: sa.Connection) -> tuple[int, int]:
    """Add the starter categories and banned words that are missing; change
    nothing that exists. Returns how many of each were added. Safe to run
    again (a test does)."""
    added_categories = 0
    rows = connection.execute(sa.text("select slug, id, path from categories")).all()
    by_slug = {slug: (category_id, path) for slug, category_id, path in rows}
    paths = {path for _, _, path in rows}
    for slug, parent_slug, position, name_en, name_am in STARTER_CATEGORIES:
        if slug in by_slug:
            continue
        parent = by_slug.get(parent_slug) if parent_slug else None
        if parent_slug and parent is None:
            continue
        path = f"{parent[1]}/{slug}" if parent else slug
        if path in paths:
            continue
        category_id = _uuid7()
        connection.execute(
            sa.text(
                "insert into categories (id, parent_id, slug, path, position) "
                "values (:id, :parent_id, :slug, :path, :position)"
            ),
            {
                "id": category_id, "parent_id": parent[0] if parent else None, "slug": slug,
                "path": path, "position": position,
            },
        )  # fmt: skip
        for language, name in (("en", name_en), ("am", name_am)):
            connection.execute(
                sa.text(
                    "insert into category_translations (category_id, language, name) "
                    "values (:category_id, :language, :name)"
                ),
                {"category_id": category_id, "language": language, "name": name},
            )
        by_slug[slug] = (category_id, path)
        paths.add(path)
        added_categories += 1

    added_terms = 0
    for term, normalized, reason in STARTER_BANNED_TERMS:
        result = connection.execute(
            sa.text(
                "insert into restricted_terms (id, term, normalized, reason) "
                "values (:id, :term, :normalized, :reason) on conflict (normalized) do nothing"
            ),
            {"id": _uuid7(), "term": term, "normalized": normalized, "reason": reason},
        )
        added_terms += result.rowcount
    return added_categories, added_terms


def upgrade() -> None:
    op.add_column(
        "products",
        sa.Column("handmade", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_products_listing_is_not_a_proposal"),
        "products",
        "owner_seller_id is null or proposed_by_seller_id is null",
    )
    op.create_index(
        "ix_products_owner_seller_id",
        "products",
        ["owner_seller_id"],
        unique=False,
        postgresql_where=sa.text("owner_seller_id is not null"),
    )

    op.add_column("offers", sa.Column("made_to_order_days", sa.SmallInteger(), nullable=True))
    op.create_check_constraint(
        op.f("ck_offers_made_to_order_days_range"),
        "offers",
        "made_to_order_days is null or made_to_order_days between 1 and 90",
    )

    op.add_column("cart_items", sa.Column("note", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_cart_items_note_length"),
        "cart_items",
        "note is null or char_length(note) between 1 and 300",
    )

    op.add_column("order_items", sa.Column("buyer_note", sa.Text(), nullable=True))
    op.add_column("order_items", sa.Column("made_to_order_days", sa.SmallInteger(), nullable=True))
    op.create_check_constraint(
        op.f("ck_order_items_buyer_note_length"),
        "order_items",
        "buyer_note is null or char_length(buyer_note) between 1 and 300",
    )
    op.create_check_constraint(
        op.f("ck_order_items_made_to_order_days_range"),
        "order_items",
        "made_to_order_days is null or made_to_order_days between 1 and 90",
    )

    op.add_column("seller_orders", sa.Column("ready_by", sa.Date(), nullable=True))
    op.create_check_constraint(
        op.f("ck_seller_orders_ready_by_once_confirmed"),
        "seller_orders",
        "ready_by is null or confirmed_at is not null",
    )

    seed_starter_lists(op.get_bind())


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")
