"""One product in several sizes and colours (D-209).

* `products.choices`: what the choices of a shop's own product differ in; empty: it has one version.
* `product_variants.choice`: one size or colour of it. Each has its own offer and its own pieces.
* `offers.own_price`: this choice has a price of its own.
* `product_images.colour`: the colour that a photo shows.
* `dispute_items.other_offer_id`: the other size that shop and buyer settled on, and `other_choice`:
  what it was called then.

Everything that is there stays as it is.

Revision ID: 0083
Revises: 0082
Create Date: 2027-01-25 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0083"
down_revision: str | None = "0082"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("products", sa.Column("choices", JSONB()))
    op.create_check_constraint(
        op.f("ck_products_choices_of_a_shops_own"),
        "products",
        "choices is null or owner_seller_id is not null",
    )
    op.add_column("product_variants", sa.Column("choice", JSONB()))
    op.add_column(
        "offers",
        sa.Column("own_price", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column("product_images", sa.Column("colour", sa.Text()))
    op.add_column("dispute_items", sa.Column("other_offer_id", UUID(as_uuid=True)))
    op.add_column("dispute_items", sa.Column("other_choice", JSONB()))
    op.create_foreign_key(
        op.f("fk_dispute_items_other_offer_id_offers"),
        "dispute_items",
        "offers",
        ["other_offer_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.execute("grant select (other_offer_id, other_choice) on dispute_items to markx_readonly")


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_dispute_items_other_offer_id_offers"), "dispute_items", type_="foreignkey"
    )
    op.drop_column("dispute_items", "other_choice")
    op.drop_column("dispute_items", "other_offer_id")
    op.drop_column("product_images", "colour")
    op.drop_column("offers", "own_price")
    op.drop_column("product_variants", "choice")
    op.drop_constraint(op.f("ck_products_choices_of_a_shops_own"), "products", type_="check")
    op.drop_column("products", "choices")
