"""The public copies of a picture, and when they are there (D-137).

A product picture is kept twice: the cleaned original in the private store, and
two WebP copies in the public one, which anybody can open who has their exact
address. The copies are there only while buyers may see the picture:

* a picture that staff or the shop took down has none;
* while MarkX staff have taken a listing down, none of its photos has one. The
  listing is a shop's own listing (its catalogue pictures), or what a shop offers
  of a shared product (the shop's own "real photos" of it). When staff lift the
  takedown the copies are made again from the original;
* while a shop is suspended (D-145) none of its listings' photos has one, nor its own
  photos of shared products, nor its logo. They come back when staff reinstate it. A
  listing that the shop had ended itself keeps its photos: buyers see them in their orders;
* a logo that its shop replaced or took down is moved to the private store.

**Nothing is lost.** The original and the row stay, and a public copy is removed
only once the original is found in the private store.

Whoever changes one of these facts queues `images.copies` in the same
transaction (`queue`). The worker then makes the store hold what it should
(`sync`), so the order in which two changes are handled does not matter, and doing
it twice does no harm. It never trusts the row alone: a pass may have ended
halfway. The row says that the copies are out before the first one is removed, and
that they are there after the last one was written. A daily job looks for pictures
and logos that were missed (`sweep`), those taken down before D-137 included.

While a backup is being made no copy is removed (`COPIES_LOCK`): the set would
name a file that is gone by the time it is copied.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, Text, and_, cast, exists, func, or_, select, update
from sqlalchemy.orm import Session, aliased

from markx.audit.models import AuditLog
from markx.catalog.models import (
    ImageKind,
    ImageStatus,
    Product,
    ProductImage,
    ProductStatus,
    ProductVariant,
)
from markx.core.db import session_scope
from markx.core.storage import (
    StorageUnavailable,
    StoredFileMissing,
    get_private_storage,
    get_public_storage,
)
from markx.images import service as images
from markx.notifications.models import Outbox
from markx.offers.models import Offer, OfferStatus
from markx.sellers.logos import kept_logo_file, logo_file
from markx.sellers.models import Seller, SellerStatus, Store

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


def _is_suspended(shop: type[Seller]) -> ColumnElement[bool]:
    """Suspended now, or closed while it was: a shop does not get its pictures back by
    closing."""
    return or_(shop.status == SellerStatus.SUSPENDED.value, shop.suspended_at.is_not(None))


def taken_down_with_its_listing() -> ColumnElement[bool]:
    """A condition on `ProductImage`: staff have taken down the listing whose
    photo it is, or have suspended its shop."""
    owner, seller = aliased(Seller), aliased(Seller)
    version3, offer3 = aliased(ProductVariant), aliased(Offer)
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
                # Not one that the shop had ended itself: buyers see it in their orders.
                and_(
                    product.status != ProductStatus.ARCHIVED.value,
                    ~exists().where(
                        version3.product_id == product.id,
                        offer3.variant_id == version3.id,
                        offer3.status == OfferStatus.REMOVED.value,
                    ),
                    exists().where(owner.id == product.owner_seller_id, _is_suspended(owner)),
                ),
            ),
        ),
    )
    version2, offer2 = aliased(ProductVariant), aliased(Offer)
    of_shop = and_(
        ProductImage.kind == ImageKind.SELLER_REAL_PHOTO.value,
        or_(
            exists().where(
                version2.product_id == ProductImage.product_id,
                offer2.variant_id == version2.id,
                offer2.seller_id == ProductImage.seller_id,
                offer2.removed_by_staff_at.is_not(None),
            ),
            exists().where(seller.id == ProductImage.seller_id, _is_suspended(seller)),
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


def queue(
    db: Session, image_ids: Iterable[uuid.UUID], *, run_after: datetime | None = None
) -> None:
    for image_id in image_ids:
        _leave(db, {"image_id": str(image_id)}, run_after)


def _leave(db: Session, payload: dict[str, str], run_after: datetime | None = None) -> None:
    when = {} if run_after is None else {"run_after": run_after}
    db.add(Outbox(topic=TOPIC_COPIES, payload=payload, **when))


def queue_logo(db: Session, logo_key: str) -> None:
    _leave(db, {"logo_key": logo_key})


def queue_for_offer(db: Session, offer: Offer) -> None:
    """Staff took this offer down, or lifted that. Which photos go with it the
    worker looks up afterwards, so that one which arrives at that very moment
    is among them."""
    _leave(db, {"offer_id": str(offer.id)})


def queue_for_listing(db: Session, product_id: uuid.UUID) -> None:
    """Staff archived a shop's own listing."""
    _leave(db, {"product_id": str(product_id)})


def queue_for_shop(db: Session, seller_id: uuid.UUID) -> None:
    """Staff suspended this shop, or reinstated it."""
    _leave(db, {"seller_id": str(seller_id)})


def _photos_of_shop(db: Session, seller_id: uuid.UUID) -> list[uuid.UUID]:
    """Those of its own listings, and its own of shared products."""
    return list(
        db.scalars(
            select(ProductImage.id)
            .join(Product, Product.id == ProductImage.product_id)
            .where(or_(Product.owner_seller_id == seller_id, ProductImage.seller_id == seller_id))
            .order_by(ProductImage.id)
        )
    )


def _photos_of_offer(db: Session, offer_id: uuid.UUID) -> list[uuid.UUID]:
    """Of a shop's own listing every photo; of a shared product the shop's own."""
    return list(
        db.scalars(
            select(ProductImage.id)
            .join(Product, Product.id == ProductImage.product_id)
            .join(ProductVariant, ProductVariant.product_id == Product.id)
            .join(Offer, Offer.variant_id == ProductVariant.id)
            .where(
                Offer.id == offer_id,
                or_(
                    Product.owner_seller_id.is_not(None), ProductImage.seller_id == Offer.seller_id
                ),
            )
            .order_by(ProductImage.id)
        )
    )


# -- doing it (the worker) ---------------------------------------------------------------

# A message that meets a backup comes back after this long, as often as it takes:
# it is not a failure, and is not counted as one.
AFTER_BACKUP = timedelta(minutes=2)


def _no_backup_meanwhile(db: Session) -> None:
    """Raises while a backup is being made, and keeps one from taking its snapshot
    until this transaction ends."""
    if not db.scalar(select(func.pg_try_advisory_xact_lock_shared(COPIES_LOCK))):
        raise BackupRunning("a backup is being made; the copies are taken out after it")


def _locked(db: Session, image_id: uuid.UUID) -> tuple[ProductImage, bool] | None:
    """The picture as it is now, held, and whether buyers may see it. None for one
    that has no public copy yet: `render_product_image` asks the same question."""
    image = db.scalar(
        select(ProductImage)
        .where(ProductImage.id == image_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if image is None or image.status in (ImageStatus.PROCESSING, ImageStatus.FAILED):
        return None
    return image, image.status == ImageStatus.READY and not is_taken_down(db, image.id)


def _say_they_are_out(image_id: uuid.UUID) -> None:
    """In a transaction of its own, before the first copy is removed: whatever
    happens then, no backup names a file that is gone, and no page shows it."""
    with session_scope() as db:
        found = _locked(db, image_id)
        if found is None:
            return
        image, wanted = found
        if wanted or image.public_copies_removed_at is not None:
            return
        _no_backup_meanwhile(db)
        if image.source_key is None or not get_private_storage().exists(image.source_key):
            raise OriginalMissing(f"picture {image.id} has no private original")
        image.public_copies_removed_at = datetime.now(UTC)


def sync(db: Session, image_id: uuid.UUID) -> None:
    """Make the public store hold what it should for one picture. A storage error
    raises, and the outbox tries again."""
    _say_they_are_out(image_id)
    found = _locked(db, image_id)
    if found is None:
        return
    image, wanted = found
    public = get_public_storage()
    files = (images.thumb_key(image), images.main_key(image))
    if not wanted:
        if image.public_copies_removed_at is None:
            raise RuntimeError("taken down a moment ago; the next try says so first")
        for file in files:
            public.delete(file)
    elif image.public_copies_removed_at is not None or not all(map(public.exists, files)):
        images.publish_copies(image, *images.draw_copies(image))
        image.public_copies_removed_at = None
    db.flush()


def move_logo(db: Session, logo_key: str) -> None:
    """A logo that no shop shows any more: its one file goes from the public to
    the private store. The record of actions keeps its key."""
    if db.scalar(select(Store.id).where(Store.logo_key == logo_key)):
        return
    _no_backup_meanwhile(db)
    public, private = get_public_storage(), get_private_storage()
    try:
        data = public.get(logo_file(logo_key))
    except StoredFileMissing:
        return  # moved already
    kept = kept_logo_file(logo_key)
    private.put(kept, data, "image/webp")
    if private.get(kept) != data:
        raise OriginalMissing("the private copy of a logo is not what was written")
    public.delete(logo_file(logo_key))


def _held_logo(db: Session, store_id: uuid.UUID) -> tuple[Store, bool] | None:
    """The store as it is now, held, and whether buyers may see its logo."""
    store = db.scalar(
        select(Store)
        .where(Store.id == store_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if store is None or store.logo_key is None:
        return None
    return store, not db.scalar(select(_is_suspended(Seller)).where(Seller.id == store.seller_id))


def _say_the_logo_is_out(store_id: uuid.UUID) -> None:
    """As `_say_they_are_out`: the private copy is made and read back first."""
    with session_scope() as db:
        found = _held_logo(db, store_id)
        if found is None:
            return
        store, wanted = found
        if wanted or store.logo_public_copy_removed_at is not None:
            return
        _no_backup_meanwhile(db)
        assert store.logo_key is not None
        private, kept = get_private_storage(), kept_logo_file(store.logo_key)
        data = get_public_storage().get(logo_file(store.logo_key))
        private.put(kept, data, "image/webp")
        if private.get(kept) != data:
            raise OriginalMissing("the private copy of a logo is not what was written")
        store.logo_public_copy_removed_at = datetime.now(UTC)


def sync_logo(db: Session, store_id: uuid.UUID) -> None:
    """Make the public store hold a shop's logo while it trades, and the private one
    while it is suspended (D-145)."""
    _say_the_logo_is_out(store_id)
    found = _held_logo(db, store_id)
    if found is None:
        return
    store, wanted = found
    assert store.logo_key is not None
    public, file = get_public_storage(), logo_file(store.logo_key)
    if not wanted:
        if store.logo_public_copy_removed_at is None:
            raise RuntimeError("suspended a moment ago; the next try says so first")
        public.delete(file)
    elif store.logo_public_copy_removed_at is not None:
        public.put(file, get_private_storage().get(kept_logo_file(store.logo_key)), "image/webp")
        store.logo_public_copy_removed_at = None
    db.flush()


def handle(db: Session, row: Outbox) -> None:
    """The outbox handler for `images.copies`."""
    payload = {key: str(value) for key, value in row.payload.items()}
    try:
        if "logo_key" in payload:
            move_logo(db, payload["logo_key"])
        elif "store_id" in payload:
            sync_logo(db, uuid.UUID(payload["store_id"]))
        elif "seller_id" in payload:
            shop = uuid.UUID(payload["seller_id"])
            queue(db, _photos_of_shop(db, shop), run_after=row.created_at)
            for store_id in db.scalars(select(Store.id).where(Store.seller_id == shop)):
                _leave(db, {"store_id": str(store_id)}, row.created_at)
        elif "offer_id" in payload:
            queue(
                db, _photos_of_offer(db, uuid.UUID(payload["offer_id"])), run_after=row.created_at
            )
        elif "product_id" in payload:
            photos = select(ProductImage.id).where(
                ProductImage.product_id == uuid.UUID(payload["product_id"])
            )
            queue(db, db.scalars(photos).all(), run_after=row.created_at)
        else:
            sync(db, uuid.UUID(payload["image_id"]))
    except BackupRunning:
        _leave(db, payload, datetime.now(UTC) + AFTER_BACKUP)


def sweep(db: Session, now: datetime) -> int:
    """The daily job: every picture whose copies are there and should not be, or
    the other way round, and every logo that no shop shows, is handed to the
    worker."""
    _name_what_staff_archived_before(db)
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
        # By chance, so that some that fail each time never keep others waiting.
        .order_by(func.random())
        .limit(SWEEP_LIMIT)
    ).all()
    halfway = [one for one in _given_up(db) if one not in wrong]
    queue(db, [*wrong, *halfway])
    return len(wrong) + len(halfway) + _sweep_logos(db) + _sweep_shops_logos(db)


def _given_up(db: Session) -> list[uuid.UUID]:
    """Pictures that are out by their row while a copy is still there: the store
    refused to remove it until the message was given up."""
    named = db.scalars(
        select(Outbox.payload["image_id"].astext)
        .where(
            Outbox.topic == TOPIC_COPIES,
            Outbox.status == "failed",
            Outbox.payload["image_id"].astext.is_not(None),
        )
        .distinct()
    ).all()
    if not named:
        return []
    out = db.scalars(
        select(ProductImage)
        .where(
            ProductImage.id.in_([uuid.UUID(one) for one in named]),
            ProductImage.public_copies_removed_at.is_not(None),
        )
        .limit(SWEEP_LIMIT)
    ).all()
    public = get_public_storage()
    try:
        return [
            image.id
            for image in out
            if public.exists(images.thumb_key(image)) or public.exists(images.main_key(image))
        ]
    except StorageUnavailable:
        return []  # the watch says so; tomorrow again


def _name_what_staff_archived_before(db: Session) -> None:
    """The listings that staff archived before the products said so: the record of
    actions knows them."""
    archived = (
        select(func.max(AuditLog.occurred_at))
        .where(
            AuditLog.target_type == "product",
            AuditLog.target_id == cast(Product.id, Text),
            AuditLog.action == "product.archive",
            AuditLog.actor_type == "staff",
        )
        .correlate(Product)
        .scalar_subquery()
    )
    db.execute(
        update(Product)
        .where(
            Product.owner_seller_id.is_not(None),
            Product.status == ProductStatus.ARCHIVED.value,
            Product.archived_by_staff_at.is_(None),
            archived.is_not(None),
        )
        .values(archived_by_staff_at=archived)
        .execution_options(synchronize_session=False)
    )


def _sweep_shops_logos(db: Session) -> int:
    """Logos of suspended shops that are public, and of the others that are not (D-145)."""
    out = Store.logo_public_copy_removed_at
    suspended = _is_suspended(Seller)
    public, wrong = get_public_storage(), []
    try:
        for store_id, key, is_out, down in db.execute(
            select(Store.id, Store.logo_key, out.is_not(None), suspended)
            .join(Seller, Seller.id == Store.seller_id)
            .where(Store.logo_key.is_not(None), or_(suspended, out.is_not(None)))
            .order_by(func.random())
            .limit(SWEEP_LIMIT)
        ):
            if is_out != down or (down and public.exists(logo_file(str(key)))):
                wrong.append(store_id)
    except StorageUnavailable:
        return 0  # the watch says that the store does not answer; tomorrow again
    for store_id in wrong:
        _leave(db, {"store_id": str(store_id)})
    return len(wrong)


def _sweep_logos(db: Session) -> int:
    """Logos that are in the public store although no shop shows them: the record of
    actions has their keys."""
    key = AuditLog.before["logo_key"].astext
    gone = db.scalars(
        select(key)
        .where(
            AuditLog.target_type == "store",
            AuditLog.action.in_(("store.logo_set", "store.logo_removed")),
            key.is_not(None),
            ~exists().where(Store.logo_key == key),
        )
        .group_by(key)
        .order_by(func.random())
        .limit(SWEEP_LIMIT)
    ).all()
    public = get_public_storage()
    try:
        left = [str(one) for one in gone if public.exists(logo_file(str(one)))]
    except StorageUnavailable:
        return 0  # the watch says that the store does not answer; tomorrow again
    for one in left:
        queue_logo(db, one)
    return len(left)
