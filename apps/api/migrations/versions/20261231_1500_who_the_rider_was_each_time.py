"""D-164: the history of a parcel keeps with whom it went out each time.

`tracking_events` gets the rider's name and number, empty on every existing row: what an earlier
rider was called is not known any more. The last one still stands on the shipment. The role for
figures does not read them (D-133: a column added later is hidden until it is granted).
`received_questions` gets who said that a delivery did not work, the shop or its rider; empty on
every existing row, which reads as before.

Revision ID: 0058
Revises: 0057
Create Date: 2026-12-31 15:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0058"
down_revision: str | None = "0057"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tracking_events", sa.Column("rider_name", sa.Text(), nullable=True))
    op.add_column("tracking_events", sa.Column("rider_phone", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_tracking_events_rider_phone_format"),
        "tracking_events",
        r"rider_phone is null or rider_phone ~ '^\+251[79][0-9]{8}$'",
    )
    op.add_column("received_questions", sa.Column("said_by", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_received_questions_said_by_allowed"),
        "received_questions",
        "said_by in ('seller', 'rider')",
    )
    # A kind of person and no person.
    op.execute("grant select (said_by) on received_questions to markx_readonly")


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
