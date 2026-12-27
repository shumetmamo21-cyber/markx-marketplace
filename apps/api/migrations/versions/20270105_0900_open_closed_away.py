"""D-171: every shop has its hours, can be away, and everybody rests on a day of rest.

`stores.week_hours`: from when to when a shop is open; empty for a shop that sells already, and
then nothing changes for it until it says its hours. `sellers.away_*`, `back_on` and `orders_from`:
"We are away". `rest_days`: the days of rest that the super administrator enters, none so far, and
`shop_rest_days` what a shop says of one. `seller_orders.answer_minutes`: how much of its open time
a shop needed to accept. All of it only adds.

Revision ID: 0063
Revises: 0062
Create Date: 2027-01-05 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0063"
down_revision: str | None = "0062"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _moment(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), nullable=True)


def _written(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def upgrade() -> None:
    op.add_column("stores", sa.Column("week_hours", postgresql.JSONB(), nullable=True))
    op.add_column("stores", _moment("hours_said_at"))
    op.create_check_constraint(
        op.f("ck_stores_week_of_seven_days"), "stores",
        "week_hours is null or (jsonb_typeof(week_hours) = 'array' and jsonb_array_length(week_hours) = 7)",
    )  # fmt: skip

    for name in ("away_since", "returned_at", "orders_from"):
        op.add_column("sellers", _moment(name))
    op.add_column("sellers", sa.Column("back_on", sa.Date(), nullable=True))
    op.add_column("sellers", sa.Column("away_by", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_sellers_away_by_allowed"), "sellers", "away_by in ('shop', 'markx')"
    )
    op.create_check_constraint(
        op.f("ck_sellers_away_since_and_by"), "sellers", "(away_since is null) = (away_by is null)"
    )
    op.create_check_constraint(
        op.f("ck_sellers_away_until_a_day"), "sellers",
        "case when away_by = 'shop' then back_on is not null else back_on is null end",
    )  # fmt: skip

    op.add_column("seller_orders", sa.Column("answer_minutes", sa.Integer(), nullable=True))
    op.create_check_constraint(
        op.f("ck_seller_orders_answer_minutes_not_negative"), "seller_orders", "answer_minutes >= 0"
    )

    op.create_table(
        "rest_days",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("name_en", sa.Text(), nullable=False),
        sa.Column("name_am", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("updated_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        _written("updated_at"),
        _written("created_at"),
        sa.CheckConstraint(
            "char_length(name_en) between 1 and 80 and char_length(name_am) between 1 and 80",
            name=op.f("ck_rest_days_has_names"),
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"], ["users.id"],
            name=op.f("fk_rest_days_updated_by_user_id_users"), ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("day", name=op.f("pk_rest_days")),
    )  # fmt: skip
    op.create_table(
        "shop_rest_days",
        sa.Column("seller_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("is_open", sa.Boolean(), nullable=False),
        sa.Column("said_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        _written("updated_at"),
        _written("created_at"),
        sa.ForeignKeyConstraint(
            ["seller_id"], ["sellers.id"],
            name=op.f("fk_shop_rest_days_seller_id_sellers"), ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["day"], ["rest_days.day"],
            name=op.f("fk_shop_rest_days_day_rest_days"), ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["said_by_user_id"], ["users.id"],
            name=op.f("fk_shop_rest_days_said_by_user_id_users"), ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("seller_id", "day", name=op.f("pk_shop_rest_days")),
    )  # fmt: skip
    # When a shop is there says nothing about a person, so the figures may read it; tables that hold
    # something about people are granted column by column.
    op.execute(
        "grant select (away_since, back_on, away_by, returned_at, orders_from) on sellers "
        "to markx_readonly"
    )
    op.execute("grant select (answer_minutes) on seller_orders to markx_readonly")


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")
