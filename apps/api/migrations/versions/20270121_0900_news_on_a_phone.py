"""News on a person's phone, without Telegram and without email (D-203).

* `phones`: a browser whose owner said yes to news, with the address of it at the browser maker's
  service and what a message to it is encrypted with.
* `kept_orders.phone_id`: an order without an account that is kept on such a phone.
* News of an order can now go out on the channel `phone` too. The rules only grow wider, so every
  row that is there keeps them.

Revision ID: 0079
Revises: 0078
Create Date: 2027-01-21 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0079"
down_revision: str | None = "0078"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _wider(table: str, name: str, rule: str) -> None:
    """The same rule, with one more thing allowed: checked without keeping anybody waiting."""
    op.execute(f"alter table {table} drop constraint {name}")
    op.execute(f"alter table {table} add constraint {name} check ({rule}) not valid")
    op.execute(f"alter table {table} validate constraint {name}")


def upgrade() -> None:
    moment = sa.DateTime(timezone=True)
    op.create_table(
        "phones",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("endpoint", sa.Text(), nullable=False),
        sa.Column("point", sa.LargeBinary(), nullable=False),
        sa.Column("secret", sa.LargeBinary(), nullable=False),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column("key_ref", sa.Text(), nullable=False),
        sa.Column("user_id", UUID(as_uuid=True)),
        sa.Column("session_id", UUID(as_uuid=True)),
        sa.Column("created_at", moment, nullable=False),
        sa.Column("said_yes_at", moment, nullable=False),
        sa.CheckConstraint(
            "endpoint like 'https://%' and length(endpoint) <= 1024",
            name=op.f("ck_phones_endpoint_is_an_address"),
        ),
        sa.CheckConstraint(
            "octet_length(point) = 65 and octet_length(secret) = 16",
            name=op.f("ck_phones_key_lengths"),
        ),
        sa.CheckConstraint("language in ('am', 'en')", name=op.f("ck_phones_language_valid")),
        sa.CheckConstraint(
            "(user_id is null) = (session_id is null)", name=op.f("ck_phones_account_by_a_sign_in")
        ),
        sa.CheckConstraint("length(key_ref) = 16", name=op.f("ck_phones_key_ref_length")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_phones_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["sessions.id"],
            name=op.f("fk_phones_session_id_sessions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_phones")),
        sa.UniqueConstraint("endpoint", name=op.f("uq_phones_endpoint")),
    )
    op.create_index(
        "ix_phones_user_id", "phones", ["user_id"], postgresql_where=sa.text("user_id is not null")
    )
    op.create_index(
        "ix_phones_session_id",
        "phones",
        ["session_id"],
        postgresql_where=sa.text("session_id is not null"),
    )
    # Nothing of whose phone it is for whoever only reads figures.
    op.execute("revoke all on phones from markx_readonly")
    op.add_column("kept_orders", sa.Column("phone_id", UUID(as_uuid=True)))
    op.create_foreign_key(
        op.f("fk_kept_orders_phone_id_phones"),
        "kept_orders",
        "phones",
        ["phone_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_kept_orders_phone_id",
        "kept_orders",
        ["phone_id"],
        postgresql_where=sa.text("phone_id is not null"),
    )
    op.create_check_constraint(
        op.f("ck_kept_orders_phone_while_kept"),
        "kept_orders",
        "phone_id is null or (channel = 'phone' and forgotten_at is null)",
    )
    _wider(
        "kept_orders", "ck_kept_orders_channel_allowed", "channel in ('telegram', 'phone', 'email')"
    )
    _wider(
        "kept_orders",
        "ck_kept_orders_by_mail_only_in_telegram",
        "by_mail_version is null or channel in ('telegram', 'phone')",
    )
    _wider(
        "notification_deliveries",
        "ck_notification_deliveries_channel_allowed",
        "channel in ('telegram', 'sms', 'email', 'phone')",
    )


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
