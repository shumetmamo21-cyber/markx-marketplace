"""D-166: news of an order reach whoever has no Telegram.

A notification may also go by email, an email may also be news of an order, and an account
remembers since when Telegram refuses MarkX's messages. Two rules about allowed words are made
wider and one empty column comes; no row changes.

Revision ID: 0060
Revises: 0059
Create Date: 2027-01-02 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0060"
down_revision: str | None = "0059"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _wider(table: str, column: str, words: str) -> None:
    name = op.f(f"ck_{table}_{column}_allowed")
    op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(name, table, f"{column} in ({words})")


def upgrade() -> None:
    _wider("notification_deliveries", "channel", "'telegram', 'sms', 'email'")
    _wider(
        "email_messages", "purpose", "'confirm', 'reset', 'test', 'notice', 'warning', 'order'"
    )
    op.add_column(
        "users", sa.Column("telegram_refused_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
