"""Goods really reach the buyer (D-182).

* `shop_deliveries.pick_up_asked_at`: when the shop first said that it sends, and so was asked whether
  its products that are for pick-up only are sent too. `pick_up_answered_at`: when it answered, or
  when there was nothing to ask. Both are empty for every shop of today: it is asked when it next says
  where it sends.

It only adds: no row changes.

Revision ID: 0070
Revises: 0069
Create Date: 2027-01-12 09:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0070"
down_revision = "0069"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for name in ("pick_up_asked_at", "pick_up_answered_at"):
        op.add_column(
            "shop_deliveries", sa.Column(name, sa.DateTime(timezone=True), nullable=True)
        )
    # Two moments, about no person: the readonly role reads them.
    op.execute(
        "grant select (pick_up_asked_at, pick_up_answered_at) on shop_deliveries to markx_readonly"
    )


def downgrade() -> None:
    for name in ("pick_up_answered_at", "pick_up_asked_at"):
        op.drop_column("shop_deliveries", name)
