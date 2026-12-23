"""D-133: the role for analysis reads nothing that belongs to signing in.

`markx_readonly` is for figures (blueprint G.11). Every new table is readable
by it unless a migration says otherwise, and the tables of signing in that
came after the first one did not. It keeps the columns of `users` that figures
need, and none that say who somebody is.

Only rights change: no table, column or row does.

Revision ID: 0040
Revises: 0039
Create Date: 2026-12-23 22:00:00+00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0040"
down_revision: str | None = "0039"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

HIDDEN = (
    "account_invitations",
    "account_recovery_codes",
    "addresses",
    "data_requests",
    "email_links",
    "email_messages",
    "known_browsers",
    "outbox",
    "seller_invitations",
    "sms_messages",
    "telegram_init_data_uses",
    "telegram_link_tokens",
    "telegram_sign_ins",
    "users",
)
USERS_COLUMNS = (
    "id", "language", "status", "buyer_reliability", "last_seen_at", "created_at", "updated_at",
)  # fmt: skip


def upgrade() -> None:
    for table in HIDDEN:
        op.execute(f"revoke all on {table} from markx_readonly")
    op.execute(f"grant select ({', '.join(USERS_COLUMNS)}) on users to markx_readonly")


def downgrade() -> None:
    raise NotImplementedError("migrations are forward-only")
