"""D-157: somebody whose mother tongue is Amharic reads every Amharic text of MarkX.

`amharic_reader_links`: links for a reader without an account. `amharic_readings`: what a
reader said of a text, and the founder's decision. Two new, empty tables; no existing row
changes.

Revision ID: 0054
Revises: 0053
Create Date: 2026-12-29 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0054"
down_revision: str | None = "0053"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ID = postgresql.UUID(as_uuid=True)
WHEN = sa.DateTime(timezone=True)


def upgrade() -> None:
    t = "amharic_reader_links"
    op.create_table(
        t,
        sa.Column("id", ID, nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column("made_by_user_id", ID, nullable=False),
        sa.Column("expires_at", WHEN, nullable=False),
        sa.Column("ended_at", WHEN, nullable=True),
        sa.Column("last_opened_at", WHEN, nullable=True),
        sa.Column("created_at", WHEN, server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("length(btrim(name)) between 1 and 80", name=op.f(f"ck_{t}_name_given")),
        sa.CheckConstraint("expires_at > created_at", name=op.f(f"ck_{t}_expires_later")),
        sa.CheckConstraint(
            "expires_at <= created_at + interval '60 days'", name=op.f(f"ck_{t}_at_most_60_days")
        ),
        sa.ForeignKeyConstraint(
            ["made_by_user_id"], ["users.id"], name=op.f(f"fk_{t}_made_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{t}")),
        sa.UniqueConstraint("token_hash", name=op.f(f"uq_{t}_token_hash")),
    )  # fmt: skip

    r = "amharic_readings"
    op.create_table(
        r,
        sa.Column("id", ID, nullable=False),
        sa.Column("text_hash", sa.Text(), nullable=False),
        sa.Column("verdict", sa.Text(), nullable=False),
        sa.Column("better", sa.Text(), nullable=True),
        sa.Column("better_hash", sa.Text(), nullable=True),
        sa.Column("link_id", ID, nullable=True),
        sa.Column("user_id", ID, nullable=True),
        sa.Column("decision", sa.Text(), nullable=True),
        sa.Column("decided_by_user_id", ID, nullable=True),
        sa.Column("decided_at", WHEN, nullable=True),
        sa.Column("live_since", WHEN, nullable=True),
        sa.Column("created_at", WHEN, server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("verdict in ('right', 'better')", name=op.f(f"ck_{r}_verdict_allowed")),
        sa.CheckConstraint("decision in ('taken', 'left')", name=op.f(f"ck_{r}_decision_allowed")),
        sa.CheckConstraint(
            "(verdict = 'better') = (better is not null) and "
            "(verdict = 'better') = (better_hash is not null)",
            name=op.f(f"ck_{r}_better_has_a_text"),
        ),
        sa.CheckConstraint(
            "live_since is null or decision = 'taken'", name=op.f(f"ck_{r}_only_taken_is_live")
        ),
        sa.CheckConstraint(
            "(link_id is null) <> (user_id is null)", name=op.f(f"ck_{r}_one_reader")
        ),
        sa.CheckConstraint(
            "decision is null or verdict = 'better'", name=op.f(f"ck_{r}_only_better_is_decided")
        ),
        sa.CheckConstraint(
            "(decision is null) = (decided_at is null) and "
            "(decision is null) = (decided_by_user_id is null)",
            name=op.f(f"ck_{r}_who_decided_and_when"),
        ),
        sa.ForeignKeyConstraint(
            ["link_id"], [f"{t}.id"], name=op.f(f"fk_{r}_link_id_{t}"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f(f"fk_{r}_user_id_users"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["decided_by_user_id"], ["users.id"], name=op.f(f"fk_{r}_decided_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{r}")),
    )  # fmt: skip
    op.create_index("ix_amharic_readings_text", r, ["text_hash", "created_at"])
    op.create_index(
        "uq_amharic_readings_one_taken", r, ["text_hash"], unique=True,
        postgresql_where=sa.text("decision = 'taken' and live_since is null"),
    )  # fmt: skip
    # Names of readers, and what they wrote: nothing of it is for figures.
    op.execute(f"revoke all on {t}, {r} from markx_readonly")


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
