"""D-146: MarkX tells its staff what came in, and each morning what waits.

* `staff_events`: a shop applied or came back, a problem was reported, the buyer of a
  digital product asked MarkX. It names the shop or the order's part, and no person.
* `staff_notices`: one message to one member of staff.
* `staff_notice_events`: which message told whom of which event: each event once.

Three new, empty tables; no existing row changes.

Revision ID: 0047
Revises: 0046
Create Date: 2026-12-25 12:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0047"
down_revision: str | None = "0046"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ID = postgresql.UUID(as_uuid=True)


def _created_at() -> sa.Column[sa.DateTime]:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "staff_events",
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("seller_id", ID, nullable=False),
        sa.Column("seller_order_id", ID, nullable=True),
        sa.Column("id", ID, nullable=False),
        _created_at(),
        sa.CheckConstraint(
            "kind in ('shop_applied', 'shop_came_back', 'problem_reported', 'digital_help')",
            name=op.f("ck_staff_events_kind_allowed"),
        ),
        sa.CheckConstraint(
            "(kind in ('shop_applied', 'shop_came_back')) = (seller_order_id is null)",
            name=op.f("ck_staff_events_order_for_an_order"),
        ),
        sa.ForeignKeyConstraint(
            ["seller_id"], ["sellers.id"], name=op.f("fk_staff_events_seller_id_sellers"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["seller_order_id"], ["seller_orders.id"],
            name=op.f("fk_staff_events_seller_order_id_seller_orders"), ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_staff_events")),
    )  # fmt: skip
    op.create_index("ix_staff_events_created_at", "staff_events", ["created_at"])
    op.create_table(
        "staff_notices",
        sa.Column("user_id", ID, nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("lists", sa.Integer(), server_default="0", nullable=False),
        sa.Column("mailed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", ID, nullable=False),
        _created_at(),
        sa.CheckConstraint(
            "kind in ('at_once', 'daily')", name=op.f("ck_staff_notices_kind_allowed")
        ),
        sa.CheckConstraint("lists >= 0", name=op.f("ck_staff_notices_lists_not_negative")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_staff_notices_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_staff_notices")),
    )  # fmt: skip
    op.create_index(
        "uq_staff_notices_daily", "staff_notices", ["user_id", "day"], unique=True,
        postgresql_where=sa.text("kind = 'daily'"),
    )  # fmt: skip
    op.create_index("ix_staff_notices_user_created", "staff_notices", ["user_id", "created_at"])
    op.create_table(
        "staff_notice_events",
        sa.Column("user_id", ID, nullable=False),
        sa.Column("event_id", ID, nullable=False),
        sa.Column("notice_id", ID, nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_staff_notice_events_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["event_id"], ["staff_events.id"],
            name=op.f("fk_staff_notice_events_event_id_staff_events"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["notice_id"], ["staff_notices.id"],
            name=op.f("fk_staff_notice_events_notice_id_staff_notices"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "event_id", name=op.f("pk_staff_notice_events")),
    )  # fmt: skip
    op.create_index("ix_staff_notice_events_notice_id", "staff_notice_events", ["notice_id"])


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
