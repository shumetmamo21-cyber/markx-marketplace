"""D-133: the role for analysis reads nothing that says who somebody is.

`markx_readonly` is for figures (blueprint G.11). Every new table is readable
by it unless a migration says otherwise, and the tables of signing in that
came after the first one did not. Nor does it read how to reach somebody, where
they live, or what they wrote: those columns are taken out of the tables that
figures need, and the rest of each table stays readable.

One index is new: what staff took down is looked for on every page of products.
No table, column or row changes.

Revision ID: 0040
Revises: 0039
Create Date: 2026-12-23 22:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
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

HIDDEN_COLUMNS = {
    "audit_log": ("before", "after", "ip"),
    "cart_items": ("note",),
    "carts": ("anon_token_hash",),
    "dispute_cases": ("description", "decision_reason"),
    "dispute_messages": ("body",),
    "fee_charges": ("reversal_note",),
    "gate_photos": ("file_key",),
    "notifications": ("params",),
    "order_items": ("buyer_note", "serial_number", "digital_key_encrypted"),
    "order_status_events": ("reason",),
    "orders": (
        "address_snapshot", "guest_phone", "guest_network_hash", "guest_browser_hash",
        "buyer_network_hash", "idempotency_key",
    ),
    "payment_attempts": ("provider_reference", "raw_result"),
    "problem_photos": ("file_key",),
    "product_requests": ("contact_phone", "note"),
    "rate_limit_counters": ("bucket",),
    "reports": ("note", "resolution_note"),
    "seller_bills": ("paid_reference",),
    "seller_orders": ("closed_reason",),
    "seller_documents": ("file_key", "review_note"),
    "sellers": (
        "legal_name", "tin", "licence_number", "contact_phone", "shop_address", "shop_latitude",
        "shop_longitude", "review_note",
    ),
    "shipments": ("rider_name", "rider_phone"),
    "tracking_events": ("note",),
}  # fmt: skip


def _read_all_but(table: str, hidden: tuple[str, ...]) -> str:
    """Grants every column the table has today, except these."""
    names = ", ".join(f"'{name}'" for name in hidden)
    return f"""
        do $$
        declare kept text;
        begin
            select string_agg(quote_ident(attname), ', ' order by attnum) into kept
            from pg_attribute
            where attrelid = 'public.{table}'::regclass and attnum > 0
              and not attisdropped and attname not in ({names});
            execute format('grant select (%s) on public.{table} to markx_readonly', kept);
        end $$
    """


def upgrade() -> None:
    op.create_index(
        "ix_offers_variant_taken_down",
        "offers",
        ["variant_id"],
        postgresql_where=sa.text("removed_by_staff_at is not null"),
    )
    for table in HIDDEN:
        op.execute(f"revoke all on {table} from markx_readonly")
    op.execute(f"grant select ({', '.join(USERS_COLUMNS)}) on users to markx_readonly")
    for table, columns in HIDDEN_COLUMNS.items():
        op.execute(f"revoke all on {table} from markx_readonly")
        op.execute(_read_all_but(table, columns))


def downgrade() -> None:
    raise NotImplementedError("migrations are forward-only")
