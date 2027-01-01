"""The founder hears of every problem with an order, until the first goal is reached (D-212).

One more kind in `staff_events`. Everything that is there stays as it is.

Revision ID: 0085
Revises: 0084
Create Date: 2027-01-27 09:00:00+00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0085"
down_revision: str | None = "0084"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KINDS = (
    "'shop_applied', 'shop_came_back', 'problem_reported', 'digital_help', 'order_came', "
    "'order_unanswered', 'order_declined', 'order_expired', 'order_failed', 'order_done', "
    "'order_problem'"
)


def upgrade() -> None:
    name = op.f("ck_staff_events_kind_allowed")
    op.drop_constraint(name, "staff_events", type_="check")
    op.create_check_constraint(name, "staff_events", f"kind in ({KINDS})")


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
