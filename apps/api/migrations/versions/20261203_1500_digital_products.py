"""Digital products (D-115, the founder's request of 3 December 2026, part 3).

A shop's own listing (D-114) may be a **digital item**, delivered in one of
three ways (`offers.digital_delivery`): a file MarkX keeps privately, a
licence key or code the shop types for each buyer, or the shop's own
download link. Nothing is carried and no stock is counted. This migration
adds:

* `offers.digital_delivery`, with the checks that a digital item is new,
  never made to order and has no delivery option (the old "at least one
  delivery option" check is replaced by one that allows a digital item);
* `digital_assets`: the file (private storage key, name, type, size, SHA-256)
  or the shop's link (encrypted), one current per offer; a replaced one
  stays, for the buyers it was released to;
* `orders.is_digital`, and `orders.delivery_zone_id` may be empty for a
  digital order only: no address, no zone, no delivery fee, and always an
  account (only the signed-in buyer may download what it releases);
* `order_items.digital_delivery`, `digital_released_at`, `digital_asset_id`
  and `digital_key_encrypted`: one copy per line, released once, with what
  it handed over;
* `shipments.mode` may be `digital`;
* five starting categories for digital items, added only where missing
  (PROVISIONAL P-115-1).

No data is changed or deleted.

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-03 15:00:00+00:00
"""

import os
import time
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (slug, parent slug, position, English name, Amharic name). Parents first.
DIGITAL_CATEGORIES: tuple[tuple[str, str | None, int, str, str], ...] = (
    ("digital-products", None, 95, "Digital products", "ዲጂታል ምርቶች"),
    ("ebooks-and-documents", "digital-products", 10, "E-books and documents", "ኢ-መጻሕፍትና ሰነዶች"),
    ("digital-photos-and-art", "digital-products", 20, "Photos and art", "ፎቶዎችና ጥበብ"),
    ("music-and-audio", "digital-products", 30, "Music and audio", "ሙዚቃና ድምፅ"),
    (
        "software-keys-and-codes", "digital-products", 40, "Software keys and codes",
        "የሶፍትዌር ቁልፎችና ኮዶች",
    ),
)  # fmt: skip


def _uuid7() -> uuid.UUID:
    """A time-ordered id, as `markx.core.ids.uuid7` makes (RFC 9562, v7)."""
    millis = time.time_ns() // 1_000_000
    value = (millis & ((1 << 48) - 1)) << 80
    value |= int.from_bytes(os.urandom(10), "big") & ((1 << 80) - 1)
    value = (value & ~(0xF << 76)) | (0x7 << 76)  # version 7
    value = (value & ~(0x3 << 62)) | (0x2 << 62)  # the RFC's variant
    return uuid.UUID(int=value)


def seed_digital_categories(connection: sa.Connection) -> int:
    """Add the digital categories that are missing; change nothing that
    exists. Returns how many were added. Safe to run again (a test does)."""
    added = 0
    rows = connection.execute(sa.text("select slug, id, path from categories")).all()
    by_slug = {slug: (category_id, path) for slug, category_id, path in rows}
    paths = {path for _, _, path in rows}
    for slug, parent_slug, position, name_en, name_am in DIGITAL_CATEGORIES:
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
        added += 1
    return added


def upgrade() -> None:
    op.add_column("offers", sa.Column("digital_delivery", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_offers_digital_delivery_allowed"),
        "offers",
        "digital_delivery in ('file', 'key', 'link')",
    )
    op.drop_constraint(op.f("ck_offers_at_least_one_delivery_option"), "offers", type_="check")
    op.create_check_constraint(
        op.f("ck_offers_at_least_one_delivery_option"),
        "offers",
        "digital_delivery is not null or delivers_by_seller_rider "
        "or delivers_by_partner_courier or offers_shop_collection",
    )
    op.create_check_constraint(
        op.f("ck_offers_digital_is_new_and_not_carried"),
        "offers",
        "digital_delivery is null or (condition = 'new' and made_to_order_days is null "
        "and not delivers_by_seller_rider and not delivers_by_partner_courier "
        "and not offers_shop_collection)",
    )

    op.create_table(
        "digital_assets",
        sa.Column("offer_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=True),
        sa.Column("file_name", sa.Text(), nullable=True),
        sa.Column("content_type", sa.Text(), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("sha256", sa.Text(), nullable=True),
        sa.Column("link_encrypted", sa.LargeBinary(), nullable=True),
        sa.Column("created_by_user_id", sa.UUID(), nullable=True),
        sa.Column("replaced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),  # fmt: skip
        sa.CheckConstraint(
            "(kind = 'file') = (storage_key is not null and file_name is not null "
            "and content_type is not null and size_bytes is not null and sha256 is not null)",
            name=op.f("ck_digital_assets_file_has_its_details"),
        ),
        sa.CheckConstraint(
            "(kind = 'link') = (link_encrypted is not null)",
            name=op.f("ck_digital_assets_link_has_its_address"),
        ),
        sa.CheckConstraint(
            "file_name is null or char_length(file_name) between 1 and 120",
            name=op.f("ck_digital_assets_file_name_length"),
        ),
        sa.CheckConstraint("kind in ('file', 'link')", name=op.f("ck_digital_assets_kind_allowed")),
        sa.CheckConstraint(
            "size_bytes is null or size_bytes > 0", name=op.f("ck_digital_assets_size_positive")
        ),
        sa.ForeignKeyConstraint(
            ["offer_id"],
            ["offers.id"],
            name=op.f("fk_digital_assets_offer_id_offers"),
            ondelete="RESTRICT",
        ),  # fmt: skip
        sa.PrimaryKeyConstraint("id", name=op.f("pk_digital_assets")),
    )
    op.create_index(
        "uq_digital_assets_current",
        "digital_assets",
        ["offer_id"],
        unique=True,
        postgresql_where=sa.text("replaced_at is null"),
    )
    # Where paid files are kept, and the shops' links: like the shops' payout
    # accounts, not for the read-only role.
    op.execute("revoke all on digital_assets from markx_readonly")

    op.add_column(
        "orders",
        sa.Column("is_digital", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.alter_column("orders", "delivery_zone_id", existing_type=sa.UUID(), nullable=True)
    op.create_check_constraint(
        op.f("ck_orders_carried_order_has_a_zone"),
        "orders",
        "is_digital or delivery_zone_id is not null",
    )
    op.create_check_constraint(
        op.f("ck_orders_digital_order_shape"),
        "orders",
        "not is_digital or (delivery_zone_id is null and delivery_total_santim = 0 "
        "and buyer_user_id is not null)",
    )

    op.add_column("order_items", sa.Column("digital_delivery", sa.Text(), nullable=True))
    op.add_column(
        "order_items",
        sa.Column("digital_released_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("order_items", sa.Column("digital_asset_id", sa.UUID(), nullable=True))
    op.add_column(
        "order_items", sa.Column("digital_key_encrypted", postgresql.BYTEA(), nullable=True)
    )
    op.create_foreign_key(
        op.f("fk_order_items_digital_asset_id_digital_assets"),
        "order_items",
        "digital_assets",
        ["digital_asset_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        op.f("ck_order_items_digital_delivery_allowed"),
        "order_items",
        "digital_delivery in ('file', 'key', 'link')",
    )
    op.create_check_constraint(
        op.f("ck_order_items_digital_is_one_copy"),
        "order_items",
        "digital_delivery is null or quantity = 1",
    )
    op.create_check_constraint(
        op.f("ck_order_items_released_only_if_digital"),
        "order_items",
        "digital_released_at is null or digital_delivery is not null",
    )
    op.create_check_constraint(
        op.f("ck_order_items_released_with_what_it_hands_over"),
        "order_items",
        "digital_released_at is null or (case digital_delivery "
        "when 'key' then digital_key_encrypted is not null and digital_asset_id is null "
        "else digital_asset_id is not null and digital_key_encrypted is null end)",
    )
    op.create_check_constraint(
        op.f("ck_order_items_nothing_handed_over_before_release"),
        "order_items",
        "digital_released_at is not null or "
        "(digital_asset_id is null and digital_key_encrypted is null)",
    )

    op.drop_constraint(op.f("ck_shipments_mode_allowed"), "shipments", type_="check")
    op.create_check_constraint(
        op.f("ck_shipments_mode_allowed"),
        "shipments",
        "mode in ('seller_rider', 'partner_courier', 'shop_collection', 'digital')",
    )

    seed_digital_categories(op.get_bind())


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")
