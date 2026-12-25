"""D-156: a photo of a shop's paper can be replaced until the application goes out.

`seller_documents.replaced_at`: when another photo took its place. The older row and its
file stay. One new, empty column; no existing row changes.

Revision ID: 0053
Revises: 0052
Create Date: 2026-12-28 14:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0053"
down_revision: str | None = "0052"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "seller_documents", sa.Column("replaced_at", sa.DateTime(timezone=True), nullable=True)
    )
    # Whoever counts papers has to know which of them count.
    op.execute("grant select (replaced_at) on seller_documents to markx_readonly")


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
