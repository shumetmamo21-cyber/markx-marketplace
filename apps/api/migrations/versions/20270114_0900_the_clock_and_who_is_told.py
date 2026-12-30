"""The clock, and who is told (D-184).

* `seller_order_reminders` may be of four kinds more: the shop has opened and heard what came while it
  was closed; goods wait at the shop; the last days of them; not sent in the time that was promised.
  Each once for an order, as the reminder before the time to answer is over.
* `rest_day_news`: a shop has been told of a day of rest for everybody, once for the shop and the day.

It only adds: no row changes.

Revision ID: 0072
Revises: 0071
Create Date: 2027-01-14 09:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0072"
down_revision = "0071"
branch_labels = None
depends_on = None

KIND = "ck_seller_order_reminders_kind_allowed"
KINDS = "'response_deadline', 'shop_opened', 'pick_up_waits', 'pick_up_last_days', 'not_sent_in_time'"


def _kinds(kinds: str) -> None:
    op.drop_constraint(op.f(KIND), "seller_order_reminders", type_="check")
    op.create_check_constraint(op.f(KIND), "seller_order_reminders", f"kind in ({kinds})")


def upgrade() -> None:
    _kinds(KINDS)
    op.create_table(
        "rest_day_news",
        sa.Column(
            "seller_id", UUID(as_uuid=True),
            sa.ForeignKey(
                "sellers.id", ondelete="RESTRICT", name="fk_rest_day_news_seller_id_sellers"
            ),
            primary_key=True,
        ),
        sa.Column(
            "day", sa.Date(),
            sa.ForeignKey(
                "rest_days.day", ondelete="RESTRICT", name="fk_rest_day_news_day_rest_days"
            ),
            primary_key=True,
        ),
        sa.Column("told_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.execute("revoke update, delete, truncate on rest_day_news from markx_app")


def downgrade() -> None:
    op.drop_table("rest_day_news")
    op.execute("delete from seller_order_reminders where kind <> 'response_deadline'")
    _kinds("'response_deadline'")
