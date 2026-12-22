"""Email (D-122): the delivery records, and the one-time links in the emails.

* `email_messages`: one row per email MarkX hands to its mail server
  (confirming an address, "Forgot password?" and the operator's test),
  written before it is sent, so the daily total holds. Never the text, the
  link or the address, only a keyed hash of the address.
* `email_links`: the one-time links. Only a keyed hash of a link's token is
  stored, and of the address it went to.
* `sessions.sign_in_method`: a new way, `email_link`: the person chose a new
  password with the link MarkX emailed them.

No existing row is changed and nothing is deleted. Until the server's four
email settings are set, both tables stay empty.

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-21 23:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0035"
down_revision: str | None = "0034"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SIGN_IN_METHODS = (
    "sms", "telegram", "mini_app", "password", "recovery_code", "email_link", "staff",
)  # fmt: skip


def _listed(values: Sequence[str]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def upgrade() -> None:
    op.drop_constraint(op.f("ck_sessions_sign_in_method_allowed"), "sessions", type_="check")
    op.create_check_constraint(
        op.f("ck_sessions_sign_in_method_allowed"),
        "sessions",
        f"sign_in_method in ({_listed(SIGN_IN_METHODS)})",
    )

    op.create_table(
        "email_links",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("email_ref", sa.LargeBinary(), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "purpose in ('confirm', 'reset')", name=op.f("ck_email_links_purpose_allowed")
        ),
        sa.CheckConstraint(
            "octet_length(token_hash) = 32", name=op.f("ck_email_links_token_hash_length")
        ),
        sa.CheckConstraint(
            "octet_length(email_ref) = 32", name=op.f("ck_email_links_email_ref_is_a_keyed_hash")
        ),
        sa.CheckConstraint(
            "expires_at > created_at", name=op.f("ck_email_links_expires_after_creation")
        ),
        sa.CheckConstraint(
            "used_at is null or revoked_at is null", name=op.f("ck_email_links_used_or_revoked")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_email_links_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_email_links")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_email_links_token_hash")),
    )
    op.create_index("ix_email_links_created", "email_links", ["created_at"], unique=False)
    op.create_index(
        "ix_email_links_user_created", "email_links", ["user_id", "created_at"], unique=False
    )

    op.create_table(
        "email_messages",
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=True),
        sa.Column("email_ref", sa.LargeBinary(), nullable=False),
        sa.Column("status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.CheckConstraint(
            "purpose in ('confirm', 'reset', 'test')", name=op.f("ck_email_messages_purpose_allowed")
        ),
        sa.CheckConstraint(
            "status in ('pending', 'accepted', 'failed', 'unknown')",
            name=op.f("ck_email_messages_status_allowed"),
        ),
        sa.CheckConstraint(
            "octet_length(email_ref) = 32", name=op.f("ck_email_messages_email_ref_is_a_keyed_hash")
        ),
        sa.CheckConstraint(
            "(purpose = 'test') = (user_id is null)",
            name=op.f("ck_email_messages_a_test_has_no_account"),
        ),
        sa.CheckConstraint(
            "(status in ('failed', 'unknown')) = (error_code is not null)",
            name=op.f("ck_email_messages_failure_has_an_error_code"),
        ),
        sa.CheckConstraint(
            "error_code is null or length(error_code) <= 64",
            name=op.f("ck_email_messages_error_code_length"),
        ),
        sa.CheckConstraint(
            "(status = 'pending') = (completed_at is null)",
            name=op.f("ck_email_messages_completed_once_answered"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_email_messages_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_email_messages")),
    )
    op.create_index("ix_email_messages_created", "email_messages", ["created_at"], unique=False)
    op.create_index(
        "ix_email_messages_user_created", "email_messages", ["user_id", "created_at"], unique=False
    )


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")
