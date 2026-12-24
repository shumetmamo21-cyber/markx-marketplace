"""D-151: staff change their own password and authenticator.

`staff_key_setups`: a new authenticator on its way, from the member's own page or by a link
that works once. The new secret stands there encrypted, only until it is used or replaced.

One new, empty table; no existing row changes.

Revision ID: 0050
Revises: 0049
Create Date: 2026-12-27 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0050"
down_revision: str | None = "0049"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

T = "staff_key_setups"
ID = postgresql.UUID(as_uuid=True)
WHEN = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        T,
        sa.Column("staff_id", ID, nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("made_by_user_id", ID, nullable=True),
        sa.Column("token_hash", sa.LargeBinary(), nullable=True),
        sa.Column("totp_secret_encrypted", sa.LargeBinary(), nullable=True),
        sa.Column("expires_at", WHEN, nullable=False),
        sa.Column("ended", sa.Text(), nullable=True),
        sa.Column("ended_at", WHEN, nullable=True),
        sa.Column("id", ID, nullable=False),
        sa.Column("created_at", WHEN, server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("kind in ('own', 'link')", name=op.f(f"ck_{T}_kind_allowed")),
        sa.CheckConstraint(
            "ended in ('used', 'replaced', 'expired', 'withdrawn')",
            name=op.f(f"ck_{T}_ended_allowed"),
        ),
        sa.CheckConstraint(
            "(kind = 'link') = (token_hash is not null)", name=op.f(f"ck_{T}_token_of_a_link")
        ),
        sa.CheckConstraint(
            "(ended is null) = (ended_at is null)", name=op.f(f"ck_{T}_ended_and_when")
        ),
        sa.CheckConstraint(
            "ended is null or totp_secret_encrypted is null",
            name=op.f(f"ck_{T}_no_secret_once_ended"),
        ),
        sa.ForeignKeyConstraint(
            ["staff_id"], ["staff_members.id"], name=op.f(f"fk_{T}_staff_id_staff_members"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["made_by_user_id"], ["users.id"], name=op.f(f"fk_{T}_made_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{T}")),
        sa.UniqueConstraint("token_hash", name=op.f(f"uq_{T}_token_hash")),
    )  # fmt: skip
    op.create_index(
        f"uq_{T}_open", T, ["staff_id"], unique=True, postgresql_where=sa.text("ended is null")
    )
    # A way into a staff account: nothing of it is for figures.
    op.execute(f"revoke all on {T} from markx_readonly")


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
