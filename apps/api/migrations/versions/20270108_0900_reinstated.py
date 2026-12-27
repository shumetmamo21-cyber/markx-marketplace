"""D-173: a shop that was suspended may answer again from the moment staff let it.

`sellers.reinstated_at`: when that was. What waited for its answer meanwhile does not count against
it. It only adds.

Revision ID: 0066
Revises: 0065
Create Date: 2027-01-08 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0066"
down_revision: str | None = "0065"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("sellers", sa.Column("reinstated_at", sa.DateTime(timezone=True), nullable=True))
    op.execute("grant select (reinstated_at) on sellers to markx_readonly")


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")
