"""D-128: an address that is not confirmed yet can be corrected (F-38, option
b, decided by the founder), and a message about a problem, a photo of it or a
suggested product, sent again after a lost connection, arrives only once.

* `users.new_email` and `new_email_asked_at`: the corrected address, until
  the link that went to it is opened. It reserves and opens nothing.
* `dispute_messages.idempotency_key`, `problem_photos.idempotency_key` and
  `products.proposal_key`: the key the page sends with each, as an order has
  one (D.10). What was written before has none.

No existing row is changed and nothing is deleted. Every new column is empty
at first and may stay so: what ran before this migration goes on working.

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-23 11:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0037"
down_revision: str | None = "0036"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EMAIL_MAX_LENGTH = 254
EMAIL_PATTERN = r"^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$"


def upgrade() -> None:
    op.add_column("users", sa.Column("new_email", sa.Text(), nullable=True))
    op.add_column(
        "users", sa.Column("new_email_asked_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_check_constraint(
        op.f("ck_users_new_email_lower_case_format"),
        "users",
        "new_email is null or (new_email = lower(new_email) "
        f"and length(new_email) <= {EMAIL_MAX_LENGTH} and new_email ~ '{EMAIL_PATTERN}')",
    )
    op.create_check_constraint(
        op.f("ck_users_new_email_with_its_time"),
        "users",
        "(new_email is null) = (new_email_asked_at is null)",
    )
    op.create_check_constraint(
        op.f("ck_users_new_email_corrects_an_unconfirmed_one"),
        "users",
        "new_email is null or (email is not null and email_confirmed_at is null "
        "and new_email <> email)",
    )

    op.add_column("dispute_messages", sa.Column("idempotency_key", sa.Text(), nullable=True))
    op.create_index(
        "uq_dispute_messages_case_author_key",
        "dispute_messages",
        ["case_id", "author_user_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key is not null"),
    )
    op.add_column("problem_photos", sa.Column("idempotency_key", sa.Text(), nullable=True))
    op.create_index(
        "uq_problem_photos_case_sender_key",
        "problem_photos",
        ["case_id", "uploaded_by_user_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key is not null"),
    )
    op.add_column("products", sa.Column("proposal_key", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_products_proposal_key_of_a_proposal"),
        "products",
        "proposal_key is null or proposed_by_seller_id is not null",
    )
    op.create_index(
        "uq_products_proposal_key",
        "products",
        ["proposed_by_seller_id", "proposal_key"],
        unique=True,
        postgresql_where=sa.text("proposal_key is not null"),
    )


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")
