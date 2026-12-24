"""D-150: whoever only left a number and was called about "not yet" is called again when
MarkX has the product.

`product_requests.not_yet_called_at` and `not_yet_called_by_user_id`: the call about
"not yet", once the better answer took its place. Both are empty for every row that exists.
Nothing is deleted and no existing row changes.

Revision ID: 0049
Revises: 0048
Create Date: 2026-12-26 21:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0049"
down_revision: str | None = "0048"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

T = "product_requests"


def upgrade() -> None:
    op.add_column(T, sa.Column("not_yet_called_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        T, sa.Column("not_yet_called_by_user_id", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.create_foreign_key(
        op.f("fk_product_requests_not_yet_called_by_user_id_users"),
        T, "users", ["not_yet_called_by_user_id"], ["id"], ondelete="RESTRICT",
    )  # fmt: skip
    op.create_check_constraint(
        op.f("ck_product_requests_not_yet_called_by_and_when"),
        T,
        "(not_yet_called_at is null) = (not_yet_called_by_user_id is null)",
    )
    # The reading role sees chosen columns of this table only (0045).
    op.execute(
        "grant select (not_yet_called_at, not_yet_called_by_user_id)"
        " on product_requests to markx_readonly"
    )


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
