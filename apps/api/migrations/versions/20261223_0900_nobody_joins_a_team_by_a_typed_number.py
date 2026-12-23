"""F-37, option a, decided by the founder (D-127): nobody joins a team by a
typed phone number, and no account is made from one. A shop's owner or
manager, and a super administrator for MarkX's staff, makes an invitation
link for one role; the person accepts it from their own signed-in account;
the one who made the link then confirms. Only the confirmation makes the
team seat or the staff account.

* `team_invitations`: the links. Only a keyed hash of a link's token is
  stored. A link is for one person and one role, it expires, and its maker
  can cancel it. A future member of staff chooses their own password and
  authenticator while accepting: both wait here, hashed and encrypted, until
  the confirmation moves them to the staff account, and are removed whenever
  the invitation ends any other way.
* `seller_members.removed_at` and `removed_by_user_id`: who took a person
  out of a shop's team, and when, so that a tap on the wrong person can be
  taken back by whoever made it, for a short while, without typing a number.

No existing row is changed and nothing is deleted. Everyone who is a member
of a team or of staff stays; the invitation links of D-121
(`account_invitations`) stay for the accounts that were made from a number
before this migration.

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-23 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0036"
down_revision: str | None = "0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KINDS = ("seller_member", "staff")
STATUSES = ("pending", "accepted", "confirmed", "declined", "cancelled", "expired")
SHOP_TEAM_ROLES = ("manager", "catalogue", "orders", "finance")
STAFF_ROLES = ("super_admin", "operations", "support", "catalogue", "finance")


def _listed(values: Sequence[str]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def upgrade() -> None:
    op.create_table(
        "team_invitations",
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("seller_id", sa.UUID(), nullable=True),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("created_by_user_id", sa.UUID(), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column("status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_by_user_id", sa.UUID(), nullable=True),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_by_user_id", sa.UUID(), nullable=True),
        sa.Column("staff_password_hash", sa.Text(), nullable=True),
        sa.Column("staff_totp_secret_encrypted", sa.LargeBinary(), nullable=True),
        sa.Column("staff_totp_step", sa.BigInteger(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            f"kind in ({_listed(KINDS)})", name=op.f("ck_team_invitations_kind_allowed")
        ),
        sa.CheckConstraint(
            f"status in ({_listed(STATUSES)})", name=op.f("ck_team_invitations_status_allowed")
        ),
        sa.CheckConstraint(
            "(kind = 'seller_member') = (seller_id is not null)",
            name=op.f("ck_team_invitations_shop_for_a_team_member"),
        ),
        sa.CheckConstraint(
            f"(kind = 'seller_member' and role in ({_listed(SHOP_TEAM_ROLES)})) "
            f"or (kind = 'staff' and role in ({_listed(STAFF_ROLES)}))",
            name=op.f("ck_team_invitations_role_of_its_kind"),
        ),
        sa.CheckConstraint(
            "expires_at > created_at", name=op.f("ck_team_invitations_expires_after_creation")
        ),
        sa.CheckConstraint(
            "octet_length(token_hash) = 32", name=op.f("ck_team_invitations_token_hash_length")
        ),
        sa.CheckConstraint(
            "(accepted_by_user_id is null) = (accepted_at is null)",
            name=op.f("ck_team_invitations_accepted_by_and_when"),
        ),
        sa.CheckConstraint(
            "status not in ('accepted', 'confirmed') or accepted_by_user_id is not null",
            name=op.f("ck_team_invitations_accepted_by_a_person"),
        ),
        sa.CheckConstraint(
            "accepted_by_user_id is null or accepted_by_user_id <> created_by_user_id",
            name=op.f("ck_team_invitations_never_accepted_by_its_maker"),
        ),
        sa.CheckConstraint(
            "(finished_at is null) = (status in ('pending', 'accepted'))",
            name=op.f("ck_team_invitations_finished_once_settled"),
        ),
        sa.CheckConstraint(
            "staff_totp_secret_encrypted is null "
            "or (kind = 'staff' and status in ('pending', 'accepted'))",
            name=op.f("ck_team_invitations_staff_secret_only_while_open"),
        ),
        sa.CheckConstraint(
            "(staff_password_hash is null and staff_totp_step is null) "
            "or (kind = 'staff' and status = 'accepted')",
            name=op.f("ck_team_invitations_staff_password_only_while_accepted"),
        ),
        sa.CheckConstraint(
            "kind <> 'staff' or status <> 'accepted' or (staff_password_hash is not null "
            "and staff_totp_secret_encrypted is not null and staff_totp_step is not null)",
            name=op.f("ck_team_invitations_accepted_staff_has_its_sign_in"),
        ),
        sa.ForeignKeyConstraint(
            ["accepted_by_user_id"],
            ["users.id"],
            name=op.f("fk_team_invitations_accepted_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_team_invitations_created_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["finished_by_user_id"],
            ["users.id"],
            name=op.f("fk_team_invitations_finished_by_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["seller_id"],
            ["sellers.id"],
            name=op.f("fk_team_invitations_seller_id_sellers"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_team_invitations")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_team_invitations_token_hash")),
    )
    op.create_index(
        "ix_team_invitations_accepted_by",
        "team_invitations",
        ["accepted_by_user_id"],
        unique=False,
    )
    op.create_index(
        "ix_team_invitations_maker_created",
        "team_invitations",
        ["created_by_user_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_team_invitations_seller_status",
        "team_invitations",
        ["seller_id", "status"],
        unique=False,
    )
    # It holds a future member of staff's password hash and authenticator
    # secret for a while: like `staff_members`, it is not for analysis.
    op.execute("revoke all on team_invitations from markx_readonly")

    op.add_column(
        "seller_members", sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("seller_members", sa.Column("removed_by_user_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_seller_members_removed_by_user_id_users"),
        "seller_members",
        "users",
        ["removed_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        op.f("ck_seller_members_removed_by_and_when"),
        "seller_members",
        "(removed_at is null) = (removed_by_user_id is null)",
    )
    op.create_check_constraint(
        op.f("ck_seller_members_removed_only_when_out"),
        "seller_members",
        "removed_at is null or not is_active",
    )


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")
