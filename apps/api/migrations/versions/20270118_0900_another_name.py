"""An order's number may begin with other letters than MX (D-196).

The first two letters of an order's number are the short form of the marketplace's name. With another
name new orders begin with other letters; every number that was given stays as it is. The rule only
grows wider, so every row that is there keeps it: the new one is added first, without reading the
table while it is held, and is looked at afterwards.

Revision ID: 0076
Revises: 0075
Create Date: 2027-01-18 09:00:00+00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0076"
down_revision: str | None = "0075"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("alter table orders drop constraint ck_orders_code_format")
    op.execute(
        "alter table orders add constraint ck_orders_code_format "
        "check (code ~ '^[A-Z]{2}-[34679ACDEFGHJKMNPQRTUVWXY]{6}$') not valid"
    )
    op.execute("alter table orders validate constraint ck_orders_code_format")


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
