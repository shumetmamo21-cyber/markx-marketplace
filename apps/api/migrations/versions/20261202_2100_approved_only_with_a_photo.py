"""A product is approved only with a photo (D-113, the founder's decision).

A buyer must always see a photo, so a product may be approved only once it
has at least one catalogue picture that is being prepared or ready
(`processing` or `ready`; never one that failed or was removed). The service
refuses it first (`product_photo_required`); this trigger is the database's
half of the same rule.

It checks only the moment a product becomes approved (a new row arriving
approved, or the status changing to approved), never a product that already
is. So a product approved before this rule keeps its status: it stays
approved, and the buyer-facing queries hide it until a ready photo exists
(`markx/catalog/visibility.py`). Nothing here changes or deletes data. A
table CHECK could not do this: it cannot look at another table.

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-02 21:00:00+00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        create function markx_check_product_approved_with_photo() returns trigger
        language plpgsql as $$
        begin
          if new.status = 'approved'
             and (tg_op = 'INSERT' or old.status is distinct from 'approved')
             and not exists (
               select 1 from product_images i
               where i.product_id = new.id
                 and i.kind = 'catalogue'
                 and i.status in ('processing', 'ready')
             ) then
            raise exception 'a product is approved only with a photo'
              using errcode = 'check_violation',
                    constraint = 'products_approved_with_photo';
          end if;
          return new;
        end
        $$
        """
    )
    op.execute(
        """
        create trigger trg_products_approved_with_photo
        before insert or update of status on products
        for each row execute function markx_check_product_approved_with_photo()
        """
    )


def downgrade() -> None:
    # Migrations are forward-only (blueprint F.3). A mistake is corrected by a
    # new migration, never by rolling the schema back.
    raise NotImplementedError("migrations are forward-only")
