"""Bills stay fair (D-189): staff give a shop more time for one bill.

* `seller_bill_more_time`: until which day, the word that the shop reads, who gave it and when. Never
  changed or deleted; more time once more is a new line.
* `seller_bills.more_time_at`: until when the newest of them runs, so that the bill is due then.

It only adds: no row changes.

Revision ID: 0073
Revises: 0072
Create Date: 2027-01-15 09:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0073"
down_revision = "0072"
branch_labels = None
depends_on = None

TABLE = "seller_bill_more_time"


def upgrade() -> None:
    op.add_column(
        "seller_bills", sa.Column("more_time_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_table(
        TABLE,
        sa.Column("bill_id", sa.UUID(), nullable=False),
        sa.Column("until", sa.Date(), nullable=False),
        sa.Column("words", sa.Text(), nullable=False),
        sa.Column("given_by_user_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(btrim(words)) between 3 and 500", name=op.f(f"ck_{TABLE}_says_why")
        ),
        sa.ForeignKeyConstraint(
            ["bill_id"], ["seller_bills.id"], name=op.f(f"fk_{TABLE}_bill_id_seller_bills"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["given_by_user_id"], ["users.id"], name=op.f(f"fk_{TABLE}_given_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
    )  # fmt: skip
    op.create_index(f"ix_{TABLE}_bill_id", TABLE, ["bill_id"])
    op.execute(
        f"create trigger trg_{TABLE}_append_only before update or delete on {TABLE} "
        "for each row execute function markx_forbid_change()"
    )
    op.execute(f"revoke update, delete, truncate on {TABLE} from markx_app")
    # The role for figures reads the days, and neither who gave them nor what was written.
    op.execute("grant select (more_time_at) on seller_bills to markx_readonly")
    op.execute(f"revoke all on {TABLE} from markx_readonly")
    op.execute(f"grant select (id, bill_id, until, created_at) on {TABLE} to markx_readonly")


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3).
    raise NotImplementedError("migrations are forward-only")
