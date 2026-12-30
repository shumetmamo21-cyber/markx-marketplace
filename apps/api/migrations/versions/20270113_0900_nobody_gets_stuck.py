"""Nobody gets stuck at the door, or at the second order (D-183).

* `phone_confirmations`: one row for each part of an order whose buyer could not show the code and
  confirmed by phone: whom MarkX's staff reached and at which number, who did it, when, and where the
  part stood before.
* `users.email_hint_closed_at`: somebody who has only Telegram has put away for good the words that an
  email address with a password opens their orders on any phone.

It only adds: no row changes.

Revision ID: 0071
Revises: 0070
Create Date: 2027-01-13 09:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0071"
down_revision = "0070"
branch_labels = None
depends_on = None

PHONE = r"^\+?[0-9][0-9 ]{2,19}$"


def upgrade() -> None:
    op.create_table(
        "phone_confirmations",
        sa.Column(
            "seller_order_id", UUID(as_uuid=True),
            sa.ForeignKey(
                "seller_orders.id", ondelete="RESTRICT",
                name="fk_phone_confirmations_seller_order_id_seller_orders",
            ),
            primary_key=True,
        ),
        sa.Column("reached", sa.Text(), nullable=False),
        sa.Column("phone", sa.Text(), nullable=False),
        sa.Column("status_before", sa.Text(), nullable=False),
        sa.Column(
            "confirmed_by_user_id", UUID(as_uuid=True),
            sa.ForeignKey(
                "users.id", ondelete="RESTRICT",
                name="fk_phone_confirmations_confirmed_by_user_id_users",
            ),
            nullable=False,
        ),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(f"phone ~ '{PHONE}'", name="ck_phone_confirmations_phone_format"),
        sa.CheckConstraint(
            "length(btrim(reached)) between 2 and 120", name="ck_phone_confirmations_reached_said"
        ),
        sa.CheckConstraint(
            "status_before in ('ready', 'out_for_delivery', 'delivery_failed')",
            name="ck_phone_confirmations_status_before_allowed",
        ),
    )
    # Whom staff reached, and the number, are nothing for the analysis role.
    op.execute("revoke all on phone_confirmations from markx_readonly")
    op.execute(
        "grant select (seller_order_id, status_before, confirmed_at) on phone_confirmations"
        " to markx_readonly"
    )
    # What was written down stays as it was written.
    op.execute("revoke update, delete, truncate on phone_confirmations from markx_app")
    op.add_column(
        "users", sa.Column("email_hint_closed_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("users", "email_hint_closed_at")
    op.drop_table("phone_confirmations")
