"""The two defects the outside review of pull request #27 found (D-119):
strangers could lock a person out (D1), and the staff recovery tool could
hand an account to whoever holds a recycled phone number (D2, rule 2a of
D-101).

* `known_browsers`: a browser that signed in to an account successfully,
  as a keyed hash of its `markx_browser` cookie. Other people's wrong
  attempts never lock it out of that account (D1).
* `otp_challenges.browser_hash`: an SMS code works only in the browser that
  asked for it, so nobody else's wrong guesses can use it up.
* `otp_locks.scope`: wrong SMS codes lock only the network address, the
  network or the known browser they came from, never the number for
  everyone. Rows from before keep the scope "number" and run out within
  15 minutes; no code writes that scope any more.
* `account_recovery_codes`: a staff code works from `usable_from` (the
  waiting period), only once approved when `needs_approval`, records the
  order whose details staff checked and why it stopped working
  (`revoked_reason`). Every open code is revoked here ("rules_changed"):
  none was made under the new rules. A code revoked before gets the same
  reason, as its own was not kept. (The table is new in `0031`, of the same
  pull request, so on a server it is still empty when this runs.)
* `telegram_link_tokens`, `telegram_sign_ins`: a new reason for refusing a
  Telegram account, `recently_recovered` (an account recovered with a staff
  code takes no new Telegram account for a few days).

No row is deleted.

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-10 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REVOKED_REASONS = (
    "replaced",
    "password_changed",
    "owner_signed_in",
    "owner_cancelled",
    "rejected",
    "rules_changed",
)
LINK_FAILURES = (
    "telegram_in_use",
    "already_connected",
    "account_inactive",
    "session_ended",
    "recently_recovered",
)
SIGN_IN_FAILURES = (
    "phone_not_ethiopian",
    "phone_on_other_telegram",
    "phone_in_use",
    "account_inactive",
    "recently_recovered",
)


def _listed(values: Sequence[str]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def upgrade() -> None:
    # -- known browsers (D1) -------------------------------------------------------------
    op.create_table(
        "known_browsers",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("browser_hash", sa.LargeBinary(), nullable=False),
        sa.Column("last_signed_in_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "octet_length(browser_hash) = 32",
            name=op.f("ck_known_browsers_browser_hash_length"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_known_browsers_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_known_browsers")),
        sa.UniqueConstraint(
            "user_id", "browser_hash", name=op.f("uq_known_browsers_user_id_browser_hash")
        ),
    )
    op.create_index("ix_known_browsers_last_signed_in_at", "known_browsers", ["last_signed_in_at"])

    # -- SMS codes: bound to the browser, locks per place (D1) ------------------------------
    op.add_column("otp_challenges", sa.Column("browser_hash", sa.LargeBinary(), nullable=True))
    op.add_column(
        "otp_locks",
        sa.Column("scope", sa.Text(), server_default="number", nullable=False),
    )
    op.drop_constraint(op.f("pk_otp_locks"), "otp_locks", type_="primary")
    op.create_primary_key(op.f("pk_otp_locks"), "otp_locks", ["phone", "scope"])

    # -- staff recovery codes (D2) -----------------------------------------------------------
    op.add_column(
        "account_recovery_codes",
        sa.Column("usable_from", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute("update account_recovery_codes set usable_from = created_at")
    op.alter_column("account_recovery_codes", "usable_from", nullable=False)
    op.add_column(
        "account_recovery_codes",
        sa.Column("needs_approval", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "account_recovery_codes", sa.Column("approved_by_user_id", sa.UUID(), nullable=True)
    )
    op.add_column(
        "account_recovery_codes",
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("account_recovery_codes", sa.Column("revoked_reason", sa.Text(), nullable=True))
    op.add_column("account_recovery_codes", sa.Column("checked_order_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_account_recovery_codes_approved_by_user_id_users"),
        "account_recovery_codes",
        "users",
        ["approved_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_account_recovery_codes_checked_order_id_orders"),
        "account_recovery_codes",
        "orders",
        ["checked_order_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    # No open code was made under the new rules: none may be used.
    op.execute(
        "update account_recovery_codes set revoked_at = now() "
        "where used_at is null and revoked_at is null"
    )
    op.execute(
        "update account_recovery_codes set revoked_reason = 'rules_changed' "
        "where revoked_at is not null"
    )
    op.create_check_constraint(
        op.f("ck_account_recovery_codes_expires_after_usable"),
        "account_recovery_codes",
        "expires_at > usable_from",
    )
    op.create_check_constraint(
        op.f("ck_account_recovery_codes_approved_together"),
        "account_recovery_codes",
        "(approved_by_user_id is null) = (approved_at is null)",
    )
    op.create_check_constraint(
        op.f("ck_account_recovery_codes_approved_by_someone_else"),
        "account_recovery_codes",
        "approved_by_user_id is null or approved_by_user_id <> issued_by_user_id",
    )
    op.create_check_constraint(
        op.f("ck_account_recovery_codes_approved_only_when_needed"),
        "account_recovery_codes",
        "approved_at is null or needs_approval",
    )
    op.create_check_constraint(
        op.f("ck_account_recovery_codes_revoked_with_a_reason"),
        "account_recovery_codes",
        "(revoked_at is null) = (revoked_reason is null)",
    )
    op.create_check_constraint(
        op.f("ck_account_recovery_codes_revoked_reason_allowed"),
        "account_recovery_codes",
        f"revoked_reason in ({_listed(REVOKED_REASONS)})",
    )

    # -- a new reason to refuse a Telegram account (D2) --------------------------------------
    op.drop_constraint(
        op.f("ck_telegram_link_tokens_failure_reason_allowed"), "telegram_link_tokens", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_telegram_link_tokens_failure_reason_allowed"),
        "telegram_link_tokens",
        f"failure_reason is null or failure_reason in ({_listed(LINK_FAILURES)})",
    )
    op.drop_constraint(
        op.f("ck_telegram_sign_ins_failure_reason_allowed"), "telegram_sign_ins", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_telegram_sign_ins_failure_reason_allowed"),
        "telegram_sign_ins",
        f"failure_reason is null or failure_reason in ({_listed(SIGN_IN_FAILURES)})",
    )


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")
