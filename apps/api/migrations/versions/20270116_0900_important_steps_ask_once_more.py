"""Important steps ask once more, and at most three addresses for one order (D-190).

* `sessions.proved_at`: when whoever holds the session last gave the right password for an important
  step. Empty: not since they signed in.
* `kept_orders.address_refs`: a keyed hash of every email address that an order without an account
  was ever sent to, three at the most.

It only adds: no row changes. What an order was sent to before is read from the row itself.

Revision ID: 0074
Revises: 0073
Create Date: 2027-01-16 09:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision = "0074"
down_revision = "0073"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sessions", sa.Column("proved_at", sa.DateTime(timezone=True)))
    op.add_column(
        "kept_orders",
        sa.Column(
            "address_refs", ARRAY(sa.LargeBinary()), nullable=False,
            server_default=sa.text("'{}'::bytea[]"),
        ),
    )
    op.create_check_constraint(
        op.f("ck_kept_orders_three_addresses"), "kept_orders", "cardinality(address_refs) <= 3"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_kept_orders_three_addresses"), "kept_orders", type_="check")
    op.drop_column("kept_orders", "address_refs")
    op.drop_column("sessions", "proved_at")
