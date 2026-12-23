"""The public copies of a picture, and when they are there (D-137).

A product picture is kept twice: the cleaned original in the private store, and
two WebP copies in the public one, which anybody can open who has their exact
address. The copies are there only while buyers may see the picture:

* a picture that staff or the shop took down has none;
* while MarkX staff have taken a listing down, none of its photos has one. The
  listing is a shop's own listing (its catalogue pictures), or what a shop offers
  of a shared product (the shop's own "real photos" of it). When staff lift the
  takedown the copies are made again from the original;
* a logo that its shop replaced or took down is moved to the private store.

**Nothing is lost.** The original and the row stay, and a public copy is removed
only once the original is found in the private store.

Whoever changes one of these facts queues `images.copies` in the same
transaction (`queue`). The worker then compares what should be there with what
is there (`sync`), so the order in which two changes are handled does not matter,
and doing it twice does no harm. A daily job looks for pictures that were missed
(`sweep`), those taken down before D-137 included.

While a backup is being made no copy is removed (`COPIES_LOCK`): the set would
name a file that is gone by the time it is copied.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import ColumnElement, and_, exists, false, func, or_, select
from sqlalchemy.orm import Session, aliased

from markx.catalog.models import ImageKind, ImageStatus, Product, ProductImage, ProductVariant
from markx.core.storage import StoredFileMissing, get_private_storage, get_public_storage
from markx.images import service as images
from markx.notifications.models import Outbox
from markx.offers.models import Offer
from markx.sellers.logos import kept_logo_file, logo_file
from markx.sellers.models import Store

TOPIC_COPIES = "images.copies"
# How many pictures the daily job hands to the worker at a time.
SWEEP_LIMIT = 500
# An advisory lock: a backup holds it alone from before its snapshot until its
# files are copied (`markx/backup/runner.py`), and whoever removes a public copy
# shares it until the row says so. Spells "MXCOPIES".
COPIES_LOCK = 0x4D58434F50494553


class BackupRunning(RuntimeError):
    """A backup is being made: the message waits and is tried again."""


class OriginalMissing(RuntimeError):
    """The private original is not there, so the public copy is not removed."""


def taken_down_with_its_listing() -> ColumnElement[bool]:
    """A condition on `ProductImage`: staff have taken down the listing whose
    photo it is."""
    product, version, offer = aliased(Product), aliased(ProductVariant), aliased(Offer)
    of_listing = and_(
        ProductImage.kind == ImageKind.CATALOGUE.value,
        exists().where(
            product.id == ProductImage.product_id,
            product.owner_seller_id.is_not(None),
            or_(
                product.archived_by_staff_at.is_not(None),
                exists().where(
                    version.product_id == product.id,
                    offer.variant_id == version.id,
                    offer.removed_by_staff_at.is_not(None),
                ),
            ),
        ),
    )
    version2, offer2 = aliased(ProductVariant), aliased(Offer)
    of_shop = and_(
        ProductImage.kind == ImageKind.SELLER_REAL_PHOTO.value,
        exists().where(
            version2.product_id == ProductImage.product_id,
            offer2.variant_id == version2.id,
            offer2.seller_id == ProductImage.seller_id,
            offer2.removed_by_staff_at.is_not(None),
        ),
    )
    return or_(of_listing, of_shop)


def is_taken_down(db: Session, image_id: uuid.UUID) -> bool:
    """The same for one picture, as the database has it now."""
    return bool(
        db.scalar(
            select(taken_down_with_its_listing())
            .select_from(ProductImage)
            .where(ProductImage.id == image_id)
        )
    )


# -- asking for it (in the transaction that changes something) ----------------------------


def queue(db: Session, image_ids: Iterable[uuid.UUID]) -> None:
    for image_id in image_ids:
        db.add(Outbox(topic=TOPIC_COPIES, payload={"image_id": str(image_id)}))


def queue_logo(db: Session, logo_key: str) -> None:
    db.add(Outbox(topic=TOPIC_COPIES, payload={"logo_key": logo_key}))


def queue_for_offer(db: Session, offer: Offer) -> None:
    """Staff took this offer down, or lifted that: the photos that go with it."""
    product = db.scalar(
        select(Product)
        .join(ProductVariant, ProductVariant.product_id == Product.id)
        .where(ProductVariant.id == offer.variant_id)
    )
    assert product is not None, "an offer always has its product"
    whose: Any = (
        ProductImage.kind == ImageKind.CATALOGUE.value
        if product.owner_seller_id is not None
        else false()
    )
    queue(
        db,
        db.scalars(
            select(ProductImage.id)
            .where(
                ProductImage.product_id == product.id,
                or_(whose, ProductImage.seller_id == offer.seller_id),
            )
            .order_by(ProductImage.id)
        ).all(),
    )


def queue_for_listing(db: Session, product_id: uuid.UUID) -> None:
    """Staff archived a shop's own listing."""
    queue(
        db,
        db.scalars(
            select(ProductImage.id)
            .where(ProductImage.product_id == product_id)
            .order_by(ProductImage.id)
        ).all(),
    )


# -- doing it (the worker) ---------------------------------------------------------------


def _no_backup_meanwhile(db: Session) -> None:
    """Raises while a backup is being made, and keeps one from taking its snapshot
    until this transaction ends."""
    if not db.scalar(select(func.pg_try_advisory_xact_lock_shared(COPIES_LOCK))):
        raise BackupRunning("a backup is being made; the copies are taken out after it")


def sync(db: Session, image_id: uuid.UUID) -> bool:
    """Make the public store hold what it should for one picture. Returns
    whether something changed. A storage error raises, and the outbox tries
    again; until then nothing is written down."""
    image = db.scalar(
        select(ProductImage)
        .where(ProductImage.id == image_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if image is None or image.status in (ImageStatus.PROCESSING, ImageStatus.FAILED):
        return False  # nothing public yet: `render_product_image` asks the same question
    wanted = image.status == ImageStatus.READY and not is_taken_down(db, image.id)
    if wanted == (image.public_copies_removed_at is None):
        return False
    if wanted:
        thumb, main = images.draw_copies(image)
        images.publish_copies(image, thumb, main)
        image.public_copies_removed_at = None
    else:
        _no_backup_meanwhile(db)
        if image.source_key is None or not get_private_storage().exists(image.source_key):
            raise OriginalMissing(f"picture {image.id} has no private original")
        public = get_public_storage()
        public.delete(images.thumb_key(image))
        public.delete(images.main_key(image))
        image.public_copies_removed_at = datetime.now(UTC)
    db.flush()
    return True


def move_logo(db: Session, logo_key: str) -> bool:
    """A logo that no shop shows any more: its one file goes from the public to
    the private store. The record of actions keeps its key."""
    if db.scalar(select(Store.id).where(Store.logo_key == logo_key)):
        return False
    _no_backup_meanwhile(db)
    public, private = get_public_storage(), get_private_storage()
    try:
        data = public.get(logo_file(logo_key))
    except StoredFileMissing:
        return False  # moved already
    kept = kept_logo_file(logo_key)
    private.put(kept, data, "image/webp")
    if private.get(kept) != data:
        raise OriginalMissing("the private copy of a logo is not what was written")
    public.delete(logo_file(logo_key))
    return True


def handle(db: Session, row: Outbox) -> None:
    """The outbox handler for `images.copies`."""
    if "logo_key" in row.payload:
        move_logo(db, str(row.payload["logo_key"]))
    else:
        sync(db, uuid.UUID(str(row.payload["image_id"])))


def sweep(db: Session, now: datetime) -> int:
    """The daily job: every picture whose copies are there and should not be, or
    the other way round, is handed to the worker."""
    down = or_(
        ProductImage.status == ImageStatus.REMOVED.value,
        and_(ProductImage.status == ImageStatus.READY.value, taken_down_with_its_listing()),
    )
    wrong = db.scalars(
        select(ProductImage.id)
        .where(
            ProductImage.processed_at.is_not(None),
            or_(
                and_(down, ProductImage.public_copies_removed_at.is_(None)),
                and_(
                    ProductImage.status == ImageStatus.READY.value,
                    ProductImage.public_copies_removed_at.is_not(None),
                    ~taken_down_with_its_listing(),
                ),
            ),
        )
        .order_by(ProductImage.id)
        .limit(SWEEP_LIMIT)
    ).all()
    queue(db, wrong)
    return len(wrong)
