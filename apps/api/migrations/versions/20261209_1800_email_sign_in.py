"""Email and password for everyone (D-119; the founder's decision of 9
December 2026), replacing "Telegram only" (decision SI-1, D-101). Telegram
stays as the second way; staff keep their own stronger sign-in, unchanged.

* `users.phone` may now be empty: an account made with an email address and
  a password has no phone number until Telegram confirms one. Every account
  still has a phone number or an email address (`phone_or_email`).
* `users.email`: unique, stored in lower case (`email_lower_case_format`),
  so two spellings that differ only in capital letters are one address.
* `users.email_confirmed_at`: empty for every address. MarkX has no domain
  yet and cannot send email, so no address is confirmed; it can be once
  email works.
* `users.password_hash`, `users.password_changed_at`: Argon2id, exactly as
  staff passwords are stored. An email always comes with a password, and a
  password with an email (`email_comes_with_a_password`).
* `sessions.sign_in_method`: how each new session was signed in. Sessions
  from before this migration keep none (they came from Telegram, an SMS
  code or the staff sign-in). A session signed in with email and password
  is not accepted for the staff step, so staff sign-in is unchanged.
* `account_recovery_codes`: one-time codes MarkX staff give a person who
  forgot their password and has no Telegram, keyed hashes only.
* `orders.buyer_network_hash`: an account with no confirmed phone number is
  no more known than a guest, so its orders carry a keyed hash of the
  network address they came from, for the guest limits counted per address
  (D-108). Empty for every existing order and for any account with a
  confirmed number.

No existing row is changed and nothing is deleted.

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-09 18:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EMAIL_PATTERN = r"^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$"
SIGN_IN_METHODS = ("sms", "telegram", "mini_app", "password", "recovery_code", "staff")


def upgrade() -> None:
    op.create_table(
        "account_recovery_codes",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("code_hash", sa.LargeBinary(), nullable=False),
        sa.Column("issued_by_user_id", sa.UUID(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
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
            "attempts between 0 and 5", name=op.f("ck_account_recovery_codes_attempts_range")
        ),
        sa.CheckConstraint(
            "expires_at > created_at", name=op.f("ck_account_recovery_codes_expires_after_creation")
        ),
        sa.CheckConstraint(
            "octet_length(code_hash) = 32", name=op.f("ck_account_recovery_codes_code_hash_length")
        ),
        sa.CheckConstraint(
            "used_at is null or revoked_at is null",
            name=op.f("ck_account_recovery_codes_used_or_revoked"),
        ),
        sa.ForeignKeyConstraint(
            ["issued_by_user_id"],
            ["users.id"],
            name=op.f("fk_account_recovery_codes_issued_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_account_recovery_codes_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_account_recovery_codes")),
        sa.UniqueConstraint("code_hash", name=op.f("uq_account_recovery_codes_code_hash")),
    )
    op.create_index(
        "ix_account_recovery_codes_user_id", "account_recovery_codes", ["user_id"], unique=False
    )
    op.create_index(
        "uq_account_recovery_codes_one_open_per_user",
        "account_recovery_codes",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("used_at is null and revoked_at is null"),
    )

    op.add_column("sessions", sa.Column("sign_in_method", sa.Text(), nullable=True))
    methods = ", ".join(f"'{m}'" for m in SIGN_IN_METHODS)
    op.create_check_constraint(
        op.f("ck_sessions_sign_in_method_allowed"), "sessions", f"sign_in_method in ({methods})"
    )

    op.add_column("users", sa.Column("email", sa.Text(), nullable=True))
    op.add_column(
        "users", sa.Column("email_confirmed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("users", sa.Column("password_hash", sa.Text(), nullable=True))
    op.add_column(
        "users", sa.Column("password_changed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.alter_column("users", "phone", existing_type=sa.TEXT(), nullable=True)
    op.create_unique_constraint(op.f("uq_users_email"), "users", ["email"])
    op.create_check_constraint(
        op.f("ck_users_phone_or_email"), "users", "phone is not null or email is not null"
    )
    op.create_check_constraint(
        op.f("ck_users_email_lower_case_format"),
        "users",
        "email is null or (email = lower(email) and length(email) <= 254 "
        f"and email ~ '{EMAIL_PATTERN}')",
    )
    op.create_check_constraint(
        op.f("ck_users_email_comes_with_a_password"),
        "users",
        "(email is null) = (password_hash is null)",
    )
    op.create_check_constraint(
        op.f("ck_users_password_changed_at_with_password"),
        "users",
        "(password_hash is null) = (password_changed_at is null)",
    )
    op.create_check_constraint(
        op.f("ck_users_confirmed_email_exists"),
        "users",
        "email_confirmed_at is null or email is not null",
    )

    op.add_column("orders", sa.Column("buyer_network_hash", sa.LargeBinary(), nullable=True))
    op.create_check_constraint(
        op.f("ck_orders_buyer_network_hash_of_an_account"),
        "orders",
        "buyer_network_hash is null or (buyer_user_id is not null "
        "and octet_length(buyer_network_hash) = 32)",
    )
    op.create_index(
        "ix_orders_buyer_network_hash",
        "orders",
        ["buyer_network_hash"],
        unique=False,
        postgresql_where=sa.text("buyer_network_hash is not null"),
    )


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")
