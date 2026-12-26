"""D-165: the super administrator hears of every order.

`staff_events` may also name what happens with an order, and, of one that is delivered and paid, its
number; `staff_notices` two more kinds of message. The two rules about the allowed kinds are made
wider and one empty column comes; no row changes.

Revision ID: 0059
Revises: 0058
Create Date: 2027-01-01 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0059"
down_revision: str | None = "0058"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ORDER_KINDS = (
    "'order_came', 'order_unanswered', 'order_declined', 'order_expired', 'order_failed', "
    "'order_done'"
)


def _wider(table: str, kinds: str) -> None:
    name = op.f(f"ck_{table}_kind_allowed")
    op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(name, table, f"kind in ({kinds})")


def upgrade() -> None:
    _wider(
        "staff_events",
        f"'shop_applied', 'shop_came_back', 'problem_reported', 'digital_help', {ORDER_KINDS}",
    )
    _wider("staff_notices", "'at_once', 'daily', 'order', 'orders_at_night'")
    op.add_column("staff_events", sa.Column("number", sa.Integer(), nullable=True))
    op.create_check_constraint(
        op.f("ck_staff_events_number_of_a_done_order"),
        "staff_events",
        "(kind = 'order_done') = (number is not null)",
    )
    op.create_index(
        "uq_staff_events_number",
        "staff_events",
        ["number"],
        unique=True,
        postgresql_where=sa.text("number is not null"),
    )


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
