"""F-36, decided by the founder (D-121): signing in with Telegram never
connects to an existing account just because the phone number matches, not
even an account that never had a Telegram account. Such an account is
reached by signing in to it with its email address and password and
connecting Telegram there, or with an invitation link made for that person.

* `telegram_sign_ins.failure_reason`: a new reason,
  `phone_on_other_account`: the number Telegram confirmed is on an account
  that never had a Telegram account, so nothing is connected, and no new
  account is made with that number (one number, one account).
* `account_invitations`: the invitation links. A shop's team manager makes
  one for a member the shop added by number, a super administrator for a
  staff account made by number, when nobody has ever signed in to that
  account. Only a keyed hash of the link's token is stored; a link is used
  once, a newer one from the same shop, or from staff, replaces an older one
  (one open link per account and maker), and it expires.
  `created_by_user_id` is who made it; empty for a link made by hand on the
  server, as MarkX's first staff account is.

No existing row is changed and nothing is deleted. Accounts that were
connected to Telegram by their number before this migration stay connected.

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-12 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0034"
down_revision: str | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SIGN_IN_FAILURES = (
    "phone_not_ethiopian",
    "phone_on_other_telegram",
    "phone_in_use",
    "account_inactive",
    "recently_recovered",
    "account_has_other_telegram",
    "telegram_in_use",
    "phone_on_other_account",
)
KINDS = ("seller_member", "staff")
STATUSES = ("pending", "opened", "used", "refused", "revoked")
INVITATION_FAILURES = (
    "phone_not_ethiopian",
    "phone_mismatch",
    "telegram_in_use",
    "account_in_use",
    "account_inactive",
    "access_removed",
    "other_access",
)


def _listed(values: Sequence[str]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def upgrade() -> None:
    op.drop_constraint(
        op.f("ck_telegram_sign_ins_failure_reason_allowed"), "telegram_sign_ins", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_telegram_sign_ins_failure_reason_allowed"),
        "telegram_sign_ins",
        f"failure_reason is null or failure_reason in ({_listed(SIGN_IN_FAILURES)})",
    )

    op.create_table(
        "account_invitations",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("seller_id", sa.UUID(), nullable=True),
        sa.Column("created_by_user_id", sa.UUID(), nullable=True),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column("status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("telegram_id", sa.BigInteger(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            f"kind in ({_listed(KINDS)})", name=op.f("ck_account_invitations_kind_allowed")
        ),
        sa.CheckConstraint(
            f"status in ({_listed(STATUSES)})", name=op.f("ck_account_invitations_status_allowed")
        ),
        sa.CheckConstraint(
            f"failure_reason is null or failure_reason in ({_listed(INVITATION_FAILURES)})",
            name=op.f("ck_account_invitations_failure_reason_allowed"),
        ),
        sa.CheckConstraint(
            "(status = 'refused') = (failure_reason is not null)",
            name=op.f("ck_account_invitations_refusal_has_a_reason"),
        ),
        sa.CheckConstraint(
            "expires_at > created_at", name=op.f("ck_account_invitations_expires_after_creation")
        ),
        sa.CheckConstraint(
            "octet_length(token_hash) = 32", name=op.f("ck_account_invitations_token_hash_length")
        ),
        sa.CheckConstraint(
            "(kind = 'seller_member') = (seller_id is not null)",
            name=op.f("ck_account_invitations_shop_for_a_team_member"),
        ),
        sa.CheckConstraint(
            "status not in ('opened', 'used', 'refused') or telegram_id is not null",
            name=op.f("ck_account_invitations_opened_by_a_telegram_account"),
        ),
        sa.CheckConstraint(
            "(finished_at is null) = (status in ('pending', 'opened'))",
            name=op.f("ck_account_invitations_finished_once_settled"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_account_invitations_created_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["seller_id"],
            ["sellers.id"],
            name=op.f("fk_account_invitations_seller_id_sellers"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_account_invitations_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_account_invitations")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_account_invitations_token_hash")),
    )
    op.create_index(
        "ix_account_invitations_telegram_status",
        "account_invitations",
        ["telegram_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_account_invitations_user_created",
        "account_invitations",
        ["user_id", "created_at"],
        unique=False,
    )
    # A staff link has no shop: two of them are one maker's too.
    op.create_index(
        "uq_account_invitations_one_open_per_maker",
        "account_invitations",
        ["user_id", "seller_id"],
        unique=True,
        postgresql_where=sa.text("status in ('pending', 'opened')"),
        postgresql_nulls_not_distinct=True,
    )


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")
