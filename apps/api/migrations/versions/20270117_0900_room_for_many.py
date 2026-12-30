"""Room for many shops and many goods (D-193).

`outbox` gets the line in which a row waits: 0 on every row that is there, which is the line of the
messages to people, as they waited until now. `scheduled_jobs` says since when a job that works in
pieces is at it. Indexes: the oldest row of a line; the order lines of a
product, which each search entry counts; the orders that are not done; the search entries by when they were written, and in
the order of a search without words.

Revision ID: 0075
Revises: 0074
Create Date: 2027-01-17 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0075"
down_revision: str | None = "0074"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "outbox", sa.Column("line", sa.SmallInteger(), server_default="0", nullable=False)
    )
    op.create_check_constraint(op.f("ck_outbox_line_known"), "outbox", "line between 0 and 3")
    op.add_column("scheduled_jobs", sa.Column("round_since", sa.DateTime(timezone=True)))
    # What waits for the search while this version takes its place goes behind the messages at once.
    op.execute(
        "update outbox set line = 3 where status = 'pending' and topic = 'search.rebuild'"
    )
    op.create_index(
        "ix_outbox_line",
        "outbox",
        ["line", "run_after", "id"],
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index("ix_order_items_product_id", "order_items", ["product_id"])
    op.create_index(
        "ix_seller_orders_not_done",
        "seller_orders",
        ["id"],
        postgresql_where=sa.text(
            "status in ('placed', 'confirmed', 'ready', 'paid', 'out_for_delivery', "
            "'delivery_failed') or (status in ('delivered', 'completed') and paid_at is null)"
        ),
    )
    op.create_index("ix_search_documents_updated_at", "search_documents", ["updated_at"])
    op.create_index(
        "ix_search_documents_popular",
        "search_documents",
        [sa.text("in_stock desc"), sa.text("popularity desc"), sa.text("seller_count desc")],
    )


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
