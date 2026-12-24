"""D-145: the pictures of a suspended shop leave the public store, and "MarkX has it
now" may follow "not yet".

* `sellers.suspended_at`: since when staff have the shop suspended.
* `stores.logo_public_copy_removed_at`: since when its picture is in the private store only.
* `product_requests.not_yet_at`: when "not yet" was said, once the better answer took
  its place.

All are empty for every row that exists: a shop that is suspended already is known by its
status, and the worker's daily look takes its pictures out. Nothing is deleted and no
existing row changes.

Revision ID: 0046
Revises: 0045
Create Date: 2026-12-25 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0046"
down_revision: str | None = "0045"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW = (
    ("sellers", "suspended_at"),
    ("stores", "logo_public_copy_removed_at"),
    ("product_requests", "not_yet_at"),
)


def upgrade() -> None:
    for table, column in NEW:
        op.add_column(table, sa.Column(column, sa.DateTime(timezone=True), nullable=True))
    # The reading role sees chosen columns of these two only (0040, 0045); a time is one.
    op.execute("grant select (suspended_at) on sellers to markx_readonly")
    op.execute("grant select (not_yet_at) on product_requests to markx_readonly")


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
