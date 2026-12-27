"""D-174: when a guest corrects the address of an order, the link in the first email ends.

`kept_orders.link_version`: the links in the emails of an order are of this version; each correction
and each "This is not mine" begins the next one. `kept_orders.by_mail_version`: a Telegram in which
the order was kept from the page behind such a link, and which ends with it. It only adds.

Revision ID: 0065
Revises: 0064
Create Date: 2027-01-07 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0065"
down_revision: str | None = "0064"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "kept_orders",
        sa.Column("link_version", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column("kept_orders", sa.Column("by_mail_version", sa.Integer(), nullable=True))
    op.create_check_constraint(
        op.f("ck_kept_orders_by_mail_only_in_telegram"), "kept_orders",
        "by_mail_version is null or channel = 'telegram'",
    )  # fmt: skip
    op.execute("grant select (link_version, by_mail_version) on kept_orders to markx_readonly")


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")
