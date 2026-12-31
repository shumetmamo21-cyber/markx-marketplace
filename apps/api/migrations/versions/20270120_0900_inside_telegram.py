"""MarkX inside Telegram (D-202).

* An account may have a Telegram account and nothing else: whoever goes on with the own Telegram
  account inside Telegram types no number and no address. The rule only grows wider, so every row
  that is there keeps it.
* `sessions.telegram_ref`: in whose Telegram the page is open in which somebody signed in. Empty:
  in an ordinary browser.
* `telegram_app_visits`: a page that Telegram opened, and whose Telegram that is, for as long as it
  may stay open. It signs nobody in by itself.
* `telegram_app_state`: whether the bot is prepared for it, as Telegram itself says.

Revision ID: 0078
Revises: 0077
Create Date: 2027-01-20 09:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0078"
down_revision: str | None = "0077"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    moment = sa.DateTime(timezone=True)
    op.execute("alter table users drop constraint ck_users_phone_or_email")
    op.execute(
        "alter table users add constraint ck_users_phone_or_email check "
        "(phone is not null or email is not null or bound_telegram_id is not null) not valid"
    )
    op.execute("alter table users validate constraint ck_users_phone_or_email")
    op.add_column("sessions", sa.Column("telegram_ref", sa.LargeBinary()))
    op.create_check_constraint(
        op.f("ck_sessions_telegram_ref_length"),
        "sessions",
        "telegram_ref is null or octet_length(telegram_ref) = 32",
    )
    op.create_table(
        "telegram_app_visits",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column("data_digest", sa.LargeBinary(), nullable=False),
        sa.Column("telegram_id", sa.BigInteger(), nullable=False),
        sa.Column("first_name", sa.Text()),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("created_at", moment, server_default=sa.text("now()"), nullable=False),
        sa.Column("expires_at", moment, nullable=False),
        sa.Column("ended_at", moment),
        sa.Column("may_write", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("phone_asked_at", moment),
        sa.Column("phone", sa.Text()),
        sa.CheckConstraint(
            "octet_length(token_hash) = 32 and octet_length(data_digest) = 32",
            name=op.f("ck_telegram_app_visits_hash_lengths"),
        ),
        sa.CheckConstraint("telegram_id > 0", name=op.f("ck_telegram_app_visits_telegram_id")),
        sa.CheckConstraint(
            "language in ('am', 'en')", name=op.f("ck_telegram_app_visits_language_valid")
        ),
        sa.CheckConstraint(
            "expires_at > created_at", name=op.f("ck_telegram_app_visits_expires_after_creation")
        ),
        sa.CheckConstraint(
            "phone is null or (phone_asked_at is not null and phone ~ '^\\+251[79][0-9]{8}$')",
            name=op.f("ck_telegram_app_visits_phone_was_asked_for"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_telegram_app_visits")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_telegram_app_visits_token_hash")),
    )
    op.create_index("ix_telegram_app_visits_telegram_id", "telegram_app_visits", ["telegram_id"])
    op.create_index("ix_telegram_app_visits_expires_at", "telegram_app_visits", ["expires_at"])
    op.create_table(
        "telegram_app_state",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("ready", sa.Boolean(), nullable=False),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("ready_since", moment),
        sa.Column("looked_at", moment, nullable=False),
        sa.Column("menu_address", sa.Text()),
        sa.CheckConstraint("id = 1", name=op.f("ck_telegram_app_state_one_row")),
        sa.CheckConstraint(
            "ready = (ready_since is not null)", name=op.f("ck_telegram_app_state_since_when")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_telegram_app_state")),
    )
    # Whose Telegram it is, the first name and the number: nothing for whoever only reads figures.
    op.execute("revoke all on telegram_app_visits from markx_readonly")


def downgrade() -> None:
    raise NotImplementedError("Migrations are forward-only (AGENTS.md)")
