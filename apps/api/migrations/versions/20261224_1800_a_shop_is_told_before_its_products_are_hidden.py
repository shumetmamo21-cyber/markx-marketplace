"""D-139: a shop is told before its products are hidden, and when they were.

* `price_reminders`: one message to a shop about its prices, at most one a day.
* `price_reminder_offers`: what a shop was last told about one product, for the
  confirmation of its price that it names.

* `offers.hidden_at`, `offers.due_unwarned_at`: when the job hid a product, and when it
  first found one due whose shop had not been warned. Empty for every row that exists.

Two new, empty tables and two empty columns. Nothing is deleted and no existing row
changes.

Revision ID: 0044
Revises: 0043
Create Date: 2026-12-24 18:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0044"
down_revision: str | None = "0043"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("offers", sa.Column("hidden_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("offers", sa.Column("due_unwarned_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "price_reminders",
        sa.Column("seller_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("template", sa.Text(), nullable=False),
        sa.Column("hidden", sa.Integer(), nullable=False),
        sa.Column("soon", sa.Integer(), nullable=False),
        sa.Column("first_day", sa.Date(), nullable=True),
        sa.Column("mailed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "template in ('seller.prices_ending', 'seller.prices_hidden', "
            "'seller.prices_hidden_and_ending')",
            name=op.f("ck_price_reminders_template_allowed"),
        ),
        sa.CheckConstraint(
            "hidden >= 0 and soon >= 0 and hidden + soon > 0",
            name=op.f("ck_price_reminders_says_something"),
        ),
        sa.CheckConstraint(
            "(soon > 0) = (first_day is not null)", name=op.f("ck_price_reminders_day_with_soon")
        ),
        sa.ForeignKeyConstraint(
            ["seller_id"], ["sellers.id"], name=op.f("fk_price_reminders_seller_id_sellers"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_price_reminders")),
        sa.UniqueConstraint("seller_id", "day", name=op.f("uq_price_reminders_seller_id_day")),
    )  # fmt: skip
    op.create_table(
        "price_reminder_offers",
        sa.Column("offer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("price_confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("days_before", sa.SmallInteger(), nullable=False),
        sa.Column("limit_days", sa.SmallInteger(), nullable=False),
        sa.Column("first_told_on", sa.Date(), nullable=False),
        sa.Column("reminder_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "days_before between 0 and 90", name=op.f("ck_price_reminder_offers_days_before_range")
        ),
        sa.ForeignKeyConstraint(
            ["offer_id"], ["offers.id"], name=op.f("fk_price_reminder_offers_offer_id_offers"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reminder_id"], ["price_reminders.id"],
            name=op.f("fk_price_reminder_offers_reminder_id_price_reminders"), ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("offer_id", name=op.f("pk_price_reminder_offers")),
    )  # fmt: skip


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
