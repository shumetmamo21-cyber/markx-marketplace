"""D-158: a link for somebody of the staff who forgot the password, or lost both keys.

`staff_key_setups.lost`: what the link is for. Links and changes that are there already are
for the authenticator, as all of them were. One new column; nothing is removed.

Revision ID: 0055
Revises: 0054
Create Date: 2026-12-30 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0055"
down_revision: str | None = "0054"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    t = "staff_key_setups"
    op.add_column(
        t, sa.Column("lost", sa.Text(), server_default="authenticator", nullable=False)
    )
    op.create_check_constraint(
        op.f(f"ck_{t}_lost_allowed"), t, "lost in ('authenticator', 'password', 'both')"
    )
    op.create_check_constraint(
        op.f(f"ck_{t}_lost_only_by_a_link"), t, "kind = 'link' or lost = 'authenticator'"
    )
    op.create_check_constraint(
        op.f(f"ck_{t}_no_new_key_for_a_password"), t,
        "lost <> 'password' or totp_secret_encrypted is null",
    )  # fmt: skip


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
