"""D-137: the public copies of a picture that was taken down are taken out of the
public store.

* `product_images.public_copies_removed_at`: when they were; empty while they are
  there. Empty for every row that exists: the worker's daily look sets it.
* `products.archived_by_staff_at`: when staff archived a shop's own listing. A
  listing that its shop ended has none. Empty for every row that exists.

Nothing is deleted and no existing row changes.

Revision ID: 0043
Revises: 0042
Create Date: 2026-12-24 15:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0043"
down_revision: str | None = "0042"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "product_images",
        sa.Column("public_copies_removed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "products", sa.Column("archived_by_staff_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
