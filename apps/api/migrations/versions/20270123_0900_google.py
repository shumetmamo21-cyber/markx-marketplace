"""Signing in with Google (D-205).

* `users.google_sub`: Google's own number for the person's account there, which never changes; one
  for one account. With it the address there, and since when.
* `google_sign_ins`: a sign-in on its way to Google and back. No word of it that opens anything is
  stored: keyed hashes alone.
* Rules that only grow wider: an account whose owner comes with Google has an email address and no
  password; a session may have been signed in with Google.

Revision ID: 0081
Revises: 0080
Create Date: 2027-01-23 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0081"
down_revision: str | None = "0080"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

METHODS = (
    "sms", "telegram", "mini_app", "password", "recovery_code", "email_link", "google", "staff",
)  # fmt: skip
STATUSES = ("waiting", "asking", "choosing", "old_way", "done", "refused")


def _listed(values: Sequence[str]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def _wider(table: str, name: str, rule: str) -> None:
    """The same rule, with one more thing allowed: checked without keeping anybody waiting."""
    op.execute(f"alter table {table} drop constraint {name}")
    op.execute(f"alter table {table} add constraint {name} check ({rule}) not valid")
    op.execute(f"alter table {table} validate constraint {name}")


def upgrade() -> None:
    moment = sa.DateTime(timezone=True)
    op.add_column("users", sa.Column("google_sub", sa.Text()))
    op.add_column("users", sa.Column("google_email", sa.Text()))
    op.add_column("users", sa.Column("google_linked_at", moment))
    op.create_unique_constraint(op.f("uq_users_google_sub"), "users", ["google_sub"])
    op.create_check_constraint(
        op.f("ck_users_google_together"), "users",
        "(google_sub is null) = (google_email is null) "
        "and (google_sub is null) = (google_linked_at is null)",
    )  # fmt: skip
    _wider(
        "users", "ck_users_email_comes_with_a_password",
        "(email is null and password_hash is null) or (email is not null and (password_hash is not null "
        "or email_confirmed_at is not null or google_sub is not null or bound_telegram_id is not null))",
    )  # fmt: skip
    _wider(
        "sessions", "ck_sessions_sign_in_method_allowed", f"sign_in_method in ({_listed(METHODS)})"
    )
    op.create_table(
        "google_sign_ins",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("state_hash", sa.LargeBinary(), nullable=False),
        sa.Column("browser_hash", sa.LargeBinary(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="waiting"),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("next", sa.Text()),
        # Somebody signed in connects it to the account of this very session.
        sa.Column("user_id", UUID(as_uuid=True)),
        sa.Column("session_id", UUID(as_uuid=True)),
        # What Google said, only while the person chooses.
        sa.Column("google_sub", sa.Text()),
        sa.Column("email", sa.Text()),
        sa.Column("vouched", sa.Boolean()),
        sa.Column("name", sa.Text()),
        sa.Column("created_at", moment, server_default=sa.text("now()"), nullable=False),
        sa.Column("expires_at", moment, nullable=False),
        sa.Column("finished_at", moment),
        sa.CheckConstraint(
            f"status in ({_listed(STATUSES)})", name=op.f("ck_google_sign_ins_status_allowed")
        ),
        sa.CheckConstraint(
            "language in ('am', 'en')", name=op.f("ck_google_sign_ins_language_allowed")
        ),
        sa.CheckConstraint(
            "octet_length(state_hash) = 32 and octet_length(browser_hash) = 32",
            name=op.f("ck_google_sign_ins_hash_length"),
        ),
        sa.CheckConstraint(
            "(user_id is null) = (session_id is null)",
            name=op.f("ck_google_sign_ins_account_with_its_session"),
        ),
        sa.CheckConstraint(
            "(google_sub is not null) = (status in ('choosing', 'old_way')) "
            "and (google_sub is null) = (email is null) "
            "and (google_sub is null) = (vouched is null) "
            "and (name is null or google_sub is not null)",
            name=op.f("ck_google_sign_ins_known_while_choosing"),
        ),
        sa.CheckConstraint(
            "(finished_at is null) = (status in ('waiting', 'asking', 'choosing', 'old_way'))",
            name=op.f("ck_google_sign_ins_finished_once_settled"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE",
            name=op.f("fk_google_sign_ins_user_id_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_google_sign_ins")),
        sa.UniqueConstraint("state_hash", name=op.f("uq_google_sign_ins_state_hash")),
    )  # fmt: skip
    op.create_index(op.f("ix_google_sign_ins_browser_hash"), "google_sign_ins", ["browser_hash"])
    op.create_index(op.f("ix_google_sign_ins_user_id"), "google_sign_ins", ["user_id"])
    op.create_index(op.f("ix_google_sign_ins_created_at"), "google_sign_ins", ["created_at"])
    # Whose Google account it is: nothing for whoever only reads figures.
    op.execute("revoke all on google_sign_ins from markx_readonly")


def downgrade() -> None:
    raise NotImplementedError("migrations are forward-only")
