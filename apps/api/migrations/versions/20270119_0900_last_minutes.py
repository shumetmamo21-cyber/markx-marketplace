"""How the last minutes are kept away from this server (D-198).

One row, which the backup service writes and the worker's watch reads: when the last piece of the
database's own log arrived at the backups' store, whether one is missing, and when the newest whole copy
was taken. It only adds a table.

Revision ID: 0077
Revises: 0076
Create Date: 2027-01-19 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0077"
down_revision: str | None = "0076"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    moment = sa.DateTime(timezone=True)
    op.create_table(
        "backup_minutes",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("began_at", moment, nullable=False),
        sa.Column("last_arrived_at", moment, nullable=True),
        sa.Column("last_piece", sa.Text(), nullable=True),
        sa.Column("gap_since", moment, nullable=True),
        sa.Column("base_at", moment, nullable=True),
        sa.Column("base_bytes", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("waiting", sa.Integer(), server_default="0", nullable=False),
        sa.Column("waiting_bytes", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("sent_bytes", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("base_error_code", sa.Text(), nullable=True),
        sa.Column("noted_at", moment, server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_backup_minutes_one_row")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_backup_minutes")),
    )
    # From here on it counts how long nothing has arrived.
    op.execute("insert into backup_minutes (id, began_at) values (1, now())")
    # The application may only read what the backup service says of itself (as `backup_runs`).
    op.execute("revoke insert, update, delete, truncate on backup_minutes from markx_app")


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
