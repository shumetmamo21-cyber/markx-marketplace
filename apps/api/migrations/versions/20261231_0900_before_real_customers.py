"""D-162: what the founder says of the marks before real customers.

`launch_words`: what MarkX cannot know itself, with a note, who said it and when, and when it was
taken back. One new, empty table, and one new, empty column (`ops_alerts.telegram_took_it_at`);
no value of an existing row changes.

Revision ID: 0057
Revises: 0056
Create Date: 2026-12-31 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0057"
down_revision: str | None = "0056"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ID = postgresql.UUID(as_uuid=True)
WHEN = sa.DateTime(timezone=True)


def upgrade() -> None:
    t = "launch_words"
    op.create_table(
        t,
        sa.Column("id", ID, nullable=False),
        sa.Column("item", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("said_by_user_id", ID, nullable=False),
        sa.Column("said_at", WHEN, nullable=False),
        sa.Column("taken_back_at", WHEN, nullable=True),
        sa.Column("taken_back_by_user_id", ID, nullable=True),
        sa.CheckConstraint(
            "item in ('legal', 'lawyer', 'secrets', 'key', 'monitor', 'devices', 'test_data', "
            "'wanted')",
            name=op.f(f"ck_{t}_item_allowed"),
        ),
        sa.CheckConstraint(
            "length(btrim(note)) between 1 and 300", name=op.f(f"ck_{t}_note_given")
        ),
        sa.CheckConstraint(
            "(taken_back_at is null) = (taken_back_by_user_id is null)",
            name=op.f(f"ck_{t}_who_took_it_back"),
        ),
        sa.ForeignKeyConstraint(
            ["said_by_user_id"], ["users.id"], name=op.f(f"fk_{t}_said_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["taken_back_by_user_id"], ["users.id"],
            name=op.f(f"fk_{t}_taken_back_by_user_id_users"), ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{t}")),
    )  # fmt: skip
    op.create_index(
        "uq_launch_words_one_open", t, ["item"], unique=True,
        postgresql_where=sa.text("taken_back_at is null"),
    )  # fmt: skip
    # When Telegram last took a message about an alarm: empty for every alarm until now.
    op.add_column("ops_alerts", sa.Column("telegram_took_it_at", WHEN, nullable=True))
    # Words of a person, for one person: nothing for figures.
    op.execute(f"revoke all on {t} from markx_readonly")


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
