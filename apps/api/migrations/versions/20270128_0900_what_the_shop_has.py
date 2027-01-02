"""A buyer may order what the shop has (D-215).

* `products.unit`: what a shop's own product is sold by: piece, as everything was, or pair, pack, kilo,
  quintal, litre, metre. Each line of an order keeps it (`order_items.unit`), and each line of a cart
  what it was when the buyer looked last (`cart_items.unit_seen`), as it does with the price.
* `products.unit_since`: when the shop said another one; the line of its prices begins there.
* `offers.most_per_order`: how many of it one order may take at most; empty: as many as there are.
* One line of a cart or an order takes up to 999 instead of 20.
* `number_proofs.phone` may wait for the number: a page asks for it before anything is typed, and Telegram
  says which one it is. `typed_at`: since when somebody has typed it in that browser; until then
  `wrong_numbers` counts the others that were typed there, the last of them as a hash (`wrong_last`).

Everything that is there stays as it is.

Revision ID: 0086
Revises: 0085
Create Date: 2027-01-28 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0086"
down_revision: str | None = "0085"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UNITS = "'piece', 'pair', 'pack', 'kilo', 'quintal', 'litre', 'metre'"


def upgrade() -> None:
    for table, column in (
        ("products", "unit"), ("order_items", "unit"), ("cart_items", "unit_seen"),
    ):  # fmt: skip
        op.add_column(
            table, sa.Column(column, sa.Text(), server_default=sa.text("'piece'"), nullable=False)
        )
        op.create_check_constraint(
            op.f(f"ck_{table}_{column}_allowed"), table, f"{column} in ({UNITS})"
        )
    op.create_check_constraint(
        op.f("ck_products_unit_of_a_shops_own"),
        "products",
        "unit = 'piece' or owner_seller_id is not null",
    )
    op.add_column("products", sa.Column("unit_since", sa.DateTime(timezone=True)))
    op.add_column("offers", sa.Column("most_per_order", sa.Integer()))
    op.create_check_constraint(
        op.f("ck_offers_most_per_order_range"),
        "offers",
        "most_per_order is null or most_per_order between 1 and 999",
    )
    for table in ("cart_items", "order_items"):
        name = op.f(f"ck_{table}_quantity_range")
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, "quantity between 1 and 999")
    # What one of it is says nothing about anybody: the analysis role reads it beside the number.
    op.execute("grant select (unit) on order_items to markx_readonly")
    op.execute("grant select (unit_seen) on cart_items to markx_readonly")
    op.alter_column("number_proofs", "phone", existing_type=sa.Text(), nullable=True)
    op.add_column("number_proofs", sa.Column("typed_at", sa.DateTime(timezone=True)))
    op.add_column(
        "number_proofs",
        sa.Column("wrong_numbers", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column("number_proofs", sa.Column("wrong_last", sa.LargeBinary()))
    # Every number that waits or is confirmed today was typed first.
    op.execute("update number_proofs set typed_at = created_at")
    op.create_check_constraint(
        op.f("ck_number_proofs_confirmed_has_its_number"),
        "number_proofs",
        "state <> 'confirmed' or phone is not null",
    )


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
