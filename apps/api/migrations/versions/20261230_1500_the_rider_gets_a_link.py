"""D-161: the rider gets a link for one delivery.

`rider_links`: one row for each link, with a keyed hash of its token, how long it works and how
it ended. One new, empty table; no existing row changes. A parcel that is on its way when this
runs has no link; its shop can make one.

Revision ID: 0056
Revises: 0055
Create Date: 2026-12-30 15:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0056"
down_revision: str | None = "0055"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ID = postgresql.UUID(as_uuid=True)
WHEN = sa.DateTime(timezone=True)


def upgrade() -> None:
    t = "rider_links"
    op.create_table(
        t,
        sa.Column("id", ID, nullable=False),
        sa.Column("shipment_id", ID, nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column("made_by", sa.Text(), nullable=False),
        sa.Column("made_by_user_id", ID, nullable=True),
        sa.Column("created_at", WHEN, nullable=False),
        sa.Column("expires_at", WHEN, nullable=False),
        sa.Column("opened_at", WHEN, nullable=True),
        sa.Column("ended_at", WHEN, nullable=True),
        sa.Column("ended", sa.Text(), nullable=True),
        sa.Column("last_try", sa.LargeBinary(), nullable=True),
        sa.CheckConstraint("made_by in ('seller', 'staff')", name=op.f(f"ck_{t}_made_by_allowed")),
        sa.CheckConstraint(
            "ended in ('replaced', 'withdrawn', 'handed_over', 'not_delivered', 'over')",
            name=op.f(f"ck_{t}_ended_allowed"),
        ),
        sa.CheckConstraint(
            "(ended is null) = (ended_at is null)", name=op.f(f"ck_{t}_how_it_ended_and_when")
        ),
        sa.CheckConstraint("expires_at > created_at", name=op.f(f"ck_{t}_expires_later")),
        sa.CheckConstraint(
            "expires_at <= created_at + interval '72 hours'", name=op.f(f"ck_{t}_at_most_72_hours")
        ),
        sa.ForeignKeyConstraint(
            ["shipment_id"], ["shipments.id"], name=op.f(f"fk_{t}_shipment_id_shipments"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{t}")),
        sa.UniqueConstraint("token_hash", name=op.f(f"uq_{t}_token_hash")),
    )  # fmt: skip
    op.create_index("ix_rider_links_shipment_id", t, ["shipment_id"])
    op.create_index(
        "uq_rider_links_one_open", t, ["shipment_id"], unique=True,
        postgresql_where=sa.text("ended_at is null"),
    )  # fmt: skip
    # What finds a link is nothing for figures.
    op.execute(f"revoke all on {t} from markx_readonly")


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
