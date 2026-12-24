"""D-147: "Your first steps" of a shop that was just approved.

* `stores.sign_taken_at`: when the shop first took its sign with the QR code.
* `stores.first_steps_closed_at`: when it closed the box.

Both are empty for every row that exists; nothing is deleted and no row changes.

Revision ID: 0048
Revises: 0047
Create Date: 2026-12-26 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0048"
down_revision: str | None = "0047"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for column in ("sign_taken_at", "first_steps_closed_at"):
        op.add_column("stores", sa.Column(column, sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
