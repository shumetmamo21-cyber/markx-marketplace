"""D-155: everybody with an account is told once of a new version of MarkX's rules.

`rule_tellings`: how far the telling of one published version has come. One new, empty
table; no existing row changes.

Revision ID: 0052
Revises: 0051
Create Date: 2026-12-28 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0052"
down_revision: str | None = "0051"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    t = "rule_tellings"
    op.create_table(
        t,
        sa.Column("rule_text_id", ID, nullable=False),
        sa.Column("up_to_user_id", ID, nullable=True),
        sa.Column("told", sa.Integer(), server_default="0", nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("told >= 0", name=op.f(f"ck_{t}_told_non_negative")),
        sa.ForeignKeyConstraint(
            ["rule_text_id"], ["rule_texts.id"], name=op.f(f"fk_{t}_rule_text_id_rule_texts"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("rule_text_id", name=op.f(f"pk_{t}")),
    )  # fmt: skip
    # As the versions themselves: nothing of it is for figures.
    op.execute(f"revoke all on {t} from markx_readonly")


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
