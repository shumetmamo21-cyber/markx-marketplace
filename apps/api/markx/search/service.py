"""Search documents: building them and keeping them fresh (blueprint F.7, F.8, P8).

One document per approved product, derived entirely from the catalogue and
the live offers, so it can be rebuilt at any time (D-051):

* `rebuild_document` reads the product as it is now and writes its document,
  or deletes it when buyers may no longer see the product (not approved, or
  without a ready photo: D-113). It is safe to run twice and in any order.
* A change that can alter a document queues a rebuild through the outbox, in
  the transaction that made the change, so the rebuild runs only after that
  change is committed and always reads it. The flush listener below catches
  every ORM change to the columns a document uses; stock and the two bulk
  offer updates queue explicitly (`queue_rebuild`, `queue_for_offers`).
* Every night the worker writes each document anew, a few at a time (`rebuild_at_night`, D-193),
  which repairs anything a change path forgot. Something that many products share (a category's
  name, a choice's name, from which level a shop's goods are shown) asks for theirs with `read_soon`.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from datetime import time as time_of_day
from itertools import batched
from typing import Any

from sqlalchemy import (
    ColumnElement,
    Text,
    cast,
    delete,
    event,
    exists,
    func,
    inspect,
    literal,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import TSVECTOR, insert
from sqlalchemy.orm import Session

from markx.audit.service import Actor, record_by
from markx.catalog import choices, visibility
from markx.catalog.models import (
    Attribute,
    AttributeOption,
    AttributeOptionTranslation,
    Brand,
    Category,
    CategoryTranslation,
    Product,
    ProductAlias,
    ProductImage,
    ProductRequest,
    ProductStatus,
    ProductTranslation,
    ProductVariant,
)
from markx.core import settings_store
from markx.core.errors import Conflict, NotFound, ValidationFailed
from markx.core.ethiopic import normalize_text, skeleton_keys
from markx.core.models import Setting
from markx.core.phone import InvalidPhoneNumber, normalize_phone
from markx.notifications.models import Outbox
from markx.offers.models import Inventory, Offer, OfferStatus
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import OrderItem, SellerOrder, SellerOrderStatus
from markx.search.models import SearchDocument, SearchShopWord, SearchSynonym
from markx.search.requests import asker, wish_of
from markx.search.vocabulary import current, lock_the_list
from markx.search.words import near_keys, root, split
from markx.sellers.models import Seller, SellerStatus

logger = logging.getLogger(__name__)

TOPIC_REBUILD = "search.rebuild"
LEVEL_TO_PUBLISH = "sellers.min_level_to_publish"
# The form of the documents that this version writes. Whoever changes what stands in one counts it
# up: `rebuild_older` then writes those of the version before anew, as soon as this one runs.
FORM = 1
# When the search is written anew each night, in Addis Ababa (PROVISIONAL P-193-2): few people are
# awake, and the backups are made later.
NIGHT = time_of_day(1, 0)
# A piece of that work: at most so many entries, and no longer than so many seconds (PROVISIONAL
# P-193-3). Between two pieces the worker does everything else.
PIECE = 200
SECONDS_AT_ONCE = 2.0
# Before MarkX: an entry of that day is to be written anew.
_LONG_AGO = datetime(2000, 1, 1, tzinfo=UTC)


# -- building one document ---------------------------------------------------------


def _facet_values(value: Any) -> list[str]:
    if isinstance(value, bool) or value is None:
        return [] if value is None else [str(value).lower()]
    if isinstance(value, (str, int, float)):
        return [str(value).lower()]
    if isinstance(value, list):
        return [item for element in value for item in _facet_values(element)]
    return []


# The first key of the transaction-scoped advisory lock that serialises
# rebuilds of one product. Any fixed number would do; this one spells "MXSR".
_REBUILD_LOCK_SPACE = 0x4D585352


def _lock_product_rebuild(db: Session, product_id: uuid.UUID) -> None:
    """Only one transaction rebuilds a product's document at a time (D-057).

    Without it, two rebuilds of one product could overlap: the one that read
    the older state could write last and leave a stale "from" price until
    the next night. Held until commit, so the second rebuild starts
    after the first is committed and, under READ COMMITTED, reads every
    change committed before it. A hash collision between two products only
    makes one wait for the other."""
    db.execute(
        select(
            func.pg_advisory_xact_lock(
                _REBUILD_LOCK_SPACE, func.hashtext(literal(str(product_id), type_=Text))
            )
        )
    )


def rebuild_document(
    db: Session, product_id: uuid.UUID, *, new_words: set[str] | None = None
) -> SearchDocument | None:
    """Write the product's search document from what the database holds now,
    or delete it when buyers may not see the product: not approved (draft,
    archived, merged) or without a ready photo (D-113). `new_words`: whoever rebuilds
    many writes their words down at the end, once (`_note_words`)."""
    _lock_product_rebuild(db, product_id)
    product = db.get(Product, product_id, populate_existing=True)
    if product is None or not visibility.is_shown(db, product):
        db.execute(delete(SearchDocument).where(SearchDocument.product_id == product_id))
        return None

    category = db.get(Category, product.category_id)
    assert category is not None
    brand = db.get(Brand, product.brand_id) if product.brand_id else None
    variants = list(
        db.scalars(
            select(ProductVariant)
            .where(ProductVariant.product_id == product.id, ProductVariant.is_active)
            .order_by(ProductVariant.position, ProductVariant.id)
        )
    )
    words: list[str] = []
    words += db.scalars(
        select(ProductTranslation.name)
        .where(ProductTranslation.product_id == product.id)
        .order_by(ProductTranslation.language)
    )
    if brand is not None:
        words.append(brand.name)
    if product.model:
        words.append(product.model)
    words += [v.model_code for v in variants if v.model_code]
    words += db.scalars(
        select(ProductAlias.alias)
        .where(ProductAlias.product_id == product.id)
        .order_by(ProductAlias.created_at, ProductAlias.id)
    )
    words += db.scalars(
        select(CategoryTranslation.name)
        .where(CategoryTranslation.category_id == category.id)
        .order_by(CategoryTranslation.language)
    )
    search_text = normalize_text(" ".join(words))
    # The offers a buyer may see, exactly as the product page filters them.
    live = db.execute(
        select(Offer, Inventory, Seller)
        .join(Inventory, Inventory.offer_id == Offer.id)
        .join(Seller, Seller.id == Offer.seller_id)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .where(
            ProductVariant.product_id == product.id,
            ProductVariant.is_active,
            Offer.status == OfferStatus.ACTIVE,
            Seller.status == SellerStatus.ACTIVE,
            Seller.bill_paused_at.is_(None),  # D-116: new orders paused
            Seller.verification_level >= settings_store.get_int(db, LEVEL_TO_PUBLISH),
        )
    ).all()
    # Made to order (D-114) can always be ordered: the shop makes it. So can
    # a digital item (D-115): nothing is on a shelf.
    there = [(o, s) for o, inv, s in live if o.unstocked or inv.on_hand - inv.reserved > 0]
    # Goods of a shop that is away can be seen, with their price, and stand behind (D-171).
    now = datetime.now(UTC)
    ordered = [(o, s) for o, s in there if s.orders_from is None or s.orders_from <= now]
    in_stock = ordered or there
    sold = {o.variant_id for o, _ in there}
    tsv, kinds, spoken = _described(db, product, category, brand, variants, sold)

    facets: dict[str, set[str]] = {"condition": {o.condition for o, _ in there}}
    for code, value in product.specs.items():
        facets.setdefault(code, set()).update(_facet_values(value))
    for variant in variants:
        for code, value in variant.attribute_values.items():
            facets.setdefault(code, set()).update(_facet_values(value))

    popularity = db.scalar(
        select(func.coalesce(func.sum(OrderItem.quantity), 0))
        .join(SellerOrder, SellerOrder.id == OrderItem.seller_order_id)
        .where(
            OrderItem.product_id == product.id,
            SellerOrder.status == SellerOrderStatus.COMPLETED,
        )
    )
    values: dict[str, Any] = {
        "search_text": search_text,
        "tsv": cast(tsv, TSVECTOR),
        "kinds": sorted(kinds) if kinds is not None else None,
        "form": FORM,
        "skeleton_keys": skeleton_keys(search_text),
        "category_id": category.id,
        "category_path": category.path,
        "brand_id": product.brand_id,
        "facets": {code: sorted(found) for code, found in facets.items() if found},
        "min_price_santim": min((o.price_santim for o, _ in in_stock), default=None),
        # A product in several sizes has one offer of its shop (D-209).
        "offer_count": len(live) if product.choices is None else min(len(live), 1),
        "seller_count": len({s.id for _, _, s in live}),
        "in_stock": bool(ordered),
        "best_seller_level": max((s.verification_level for _, _, s in live), default=0),
        "freshest_price_at": max((o.price_confirmed_at for o, _, _ in live), default=None),
        "popularity": int(popularity or 0),
        "updated_at": func.now(),
    }
    db.execute(
        insert(SearchDocument)
        .values(product_id=product.id, **values)
        .on_conflict_do_update(index_elements=[SearchDocument.product_id], set_=values)
    )
    if new_words is None:
        _note_words(db, spoken)
    else:
        new_words |= spoken
    return db.get(SearchDocument, product.id, populate_existing=True)


# What a word of a document belongs to: the goods' own name; its brand, model and versions;
# its category; the categories above (D-169).
NAME, BESIDE, CATEGORY, ABOVE = "A", "B", "C", "D"
# Between two texts, so that no phrase begins in one and ends in the next.
_APART = 10


def _described(
    db: Session,
    product: Product,
    category: Category,
    brand: Brand | None,
    variants: Sequence[ProductVariant],
    sold: set[uuid.UUID],
) -> tuple[str, set[str] | None, set[str]]:
    """The words of a product by where they stand, each beside its root; what kind of thing it
    is; and the words themselves."""
    names = list(
        db.scalars(
            select(ProductTranslation.name)
            .where(ProductTranslation.product_id == product.id)
            .order_by(ProductTranslation.language)
        )
    )
    aliases = db.scalars(
        select(ProductAlias.alias)
        .where(ProductAlias.product_id == product.id)
        .order_by(ProductAlias.created_at, ProductAlias.id)
    )
    # Sizes and colours that are there, so that "shoes 41" finds a pair in 41 (D-209). One that is
    # sold out comes back with its pieces (`offers.service._movement`).
    there = [
        word
        for variant in variants
        if variant.choice is not None and variant.id in sold
        for word in choices.searched(product.choices, variant.choice)
    ]
    chosen = {
        (code, str(value).lower())
        for source in (product.specs, *(variant.attribute_values for variant in variants))
        for code, values in source.items()
        for value in _facet_values(values)
    }
    labels = [
        label
        for code, option, label in db.execute(
            select(Attribute.code, AttributeOption.code, AttributeOptionTranslation.label)
            .join(AttributeOption, AttributeOption.attribute_id == Attribute.id)
            .join(AttributeOptionTranslation, AttributeOptionTranslation.option_id == AttributeOption.id)
            .where(Attribute.code.in_({code for code, _ in chosen}))
            .order_by(Attribute.code, AttributeOption.position, AttributeOptionTranslation.language)
        )
        if (code, option) in chosen
    ] if chosen else []  # fmt: skip
    beside = [
        *([brand.name] if brand is not None else []),
        *([product.model] if product.model else []),
        *(variant.model_code for variant in variants if variant.model_code),
        *aliases,
        *labels,
        *dict.fromkeys(there),
    ]
    called: dict[str, list[str]] = {}
    for path, name in db.execute(
        select(Category.path, CategoryTranslation.name)
        .join(CategoryTranslation, CategoryTranslation.category_id == Category.id)
        .where(Category.path.in_(_paths_to(category.path)))
        .order_by(Category.path, CategoryTranslation.language)
    ):
        called.setdefault(path, []).append(name)
    own = called.pop(category.path, [])
    above = [name for several in called.values() for name in several]

    places: dict[str, list[str]] = {}
    spoken: set[str] = set()
    at = 1
    for weight, texts in ((NAME, names), (BESIDE, beside), (CATEGORY, own), (ABOVE, above)):
        for text in texts:
            for word in split(text):
                for form in dict.fromkeys((word, root(word))):
                    places.setdefault(form, []).append(f"{at}{weight}")
                if not any(char.isdigit() for char in word):
                    spoken.add(word)
                at += 1
            at += _APART
    # A word may stand at 255 places, and none later than 16383; no real name comes near.
    tsv = " ".join(f"'{form}':{','.join(found[:200])}" for form, found in places.items())

    words = current(db)
    kinds: set[str] = set()
    says = False
    for name in names:
        found, named = words.kinds_of(name, brand.name if brand is not None else None)
        kinds |= found
        says = says or named
    if not kinds and says:
        return tsv, None, spoken
    by_category = {code for name in own for code in words.kinds_of(name)[0]}
    kinds |= words.together_with(kinds, by_category) if kinds else by_category
    if not kinds:
        return tsv, None, spoken
    # What its categories are called: "furniture" finds a lamp that stands there, after the rest.
    places_of = {code for name in (*own, *above) for code in words.kinds_of(name)[0]}
    kinds |= {f"~{code}" for code in places_of if code[0] not in "=?"}
    return tsv, kinds, spoken


def _paths_to(path: str) -> list[str]:
    parts = path.split("/")
    return ["/".join(parts[: count + 1]) for count in range(len(parts))]


# The second advisory lock of a rebuild ("MXSW"): it is the last that a transaction takes.
_WORDS_LOCK = 0x4D585357


def _note_words(db: Session, spoken: set[str]) -> None:
    """The words that no product had yet. Two transactions that write the same new words wait
    for each other here, one after the other, and never in a circle."""
    if not spoken:
        return
    known = set(
        db.scalars(select(SearchShopWord.word).where(SearchShopWord.word.in_(sorted(spoken))))
    )
    new = sorted(word for word in spoken - known if len(word) <= 100)
    if not new:
        return
    db.execute(select(func.pg_advisory_xact_lock(_WORDS_LOCK)))
    for some in batched(new, 5000, strict=False):
        db.execute(
            insert(SearchShopWord)
            .values([{"word": word, "near": near_keys(word)} for word in some])
            .on_conflict_do_nothing()
        )


def rebuild_all(db: Session) -> int:
    """Every document, rebuilt at once, in one transaction: for a test and a rehearsal, never for a
    server (`rebuild_at_night`). Returns how many products were looked at."""
    ids = list(
        db.scalars(
            select(Product.id)
            .where(Product.status == ProductStatus.APPROVED)
            .union(select(SearchDocument.product_id))
        )
    )
    spoken: set[str] = set()
    for product_id in sorted(ids):
        rebuild_document(db, product_id, new_words=spoken)
    _note_words(db, spoken)
    return len(ids)


@dataclass(frozen=True, slots=True)
class Piece:
    tried: int
    failed: int

    @property
    def written(self) -> int:
        return self.tried - self.failed


def _rebuild_some(db: Session, ids: Sequence[uuid.UUID], now: datetime) -> Piece:
    """A piece: as many of these as fit into `SECONDS_AT_ONCE`, at least one. Until its transaction
    ends nothing else of the worker goes on (D-193)."""
    began = time.monotonic()
    spoken: set[str] = set()
    done: list[uuid.UUID] = []
    failed = 0
    # In one order everywhere: two that write several entries never wait for each other in a circle.
    for product_id in sorted(ids):
        words: set[str] = set()
        try:
            # One that fails is undone alone, and holds up none of the others.
            with db.begin_nested():
                rebuild_document(db, product_id, new_words=words)
        except Exception:
            failed += 1
            logger.exception("a search entry not written", extra={"product_id": str(product_id)})
        else:
            spoken |= words
        done.append(product_id)
        if time.monotonic() - began > SECONDS_AT_ONCE:
            break
    _note_words(db, spoken)
    # Read by the clock of whoever asks, which a test or the play may move.
    db.execute(
        update(SearchDocument)
        .where(SearchDocument.product_id.in_(done), SearchDocument.updated_at < now)
        .values(updated_at=now)
    )
    return Piece(len(done), failed)


class NoEntryCanBeWritten(RuntimeError):
    """Not one entry of the search can be written: something is wrong with all of them."""


# So many others are tried when a whole piece came to nothing.
_OTHERS = 5


def _could_be_written(db: Session, product_id: uuid.UUID) -> bool:
    """Tried, and undone again: its turn comes as it would have come."""
    trial = db.begin_nested()
    try:
        rebuild_document(db, product_id, new_words=set())
    except Exception:
        return False
    else:
        return True
    finally:
        trial.rollback()


def _unless_all_fail(db: Session, piece: Piece, now: datetime) -> Piece:
    """An entry that fails has had its turn and holds up none of the others. But where a whole piece
    came to nothing, and the newest entries fail as well, no entry can be written: then the job fails
    too (D-200), so it is tried again and staff hear of it, as of every job that fails."""
    if piece.written or not piece.tried:
        return piece
    others = db.scalars(
        select(SearchDocument.product_id)
        .where(SearchDocument.updated_at < now)  # those of the piece have had their turn
        .order_by(SearchDocument.updated_at.desc(), SearchDocument.product_id.desc())
        .limit(_OTHERS)
    ).all()
    if any(_could_be_written(db, one) for one in others):
        return piece
    raise NoEntryCanBeWritten(f"{piece.tried} search entries tried, and not one could be written")


def _oldest(db: Session, before: datetime) -> list[uuid.UUID]:
    return list(
        db.scalars(
            select(SearchDocument.product_id)
            .where(SearchDocument.updated_at < before)
            .order_by(SearchDocument.updated_at, SearchDocument.product_id)
            .limit(PIECE)
        )
    )


def rebuild_older(db: Session, now: datetime | None = None) -> int:
    """The documents that an earlier version wrote (D-169), which the search reads only in part, and
    those that `read_soon` names. A piece of them; the scheduled job goes on until none is left."""
    now = now or datetime.now(UTC)
    ids = list(
        db.scalars(
            select(SearchDocument.product_id)
            .where(SearchDocument.form < FORM)
            .order_by(SearchDocument.product_id)
            .limit(PIECE)
        )
    )
    # One that cannot be written waits for the next version. It holds up none of the others, and never
    # makes this go on for ever.
    if ids and (written := _unless_all_fail(db, _rebuild_some(db, ids, now), now).written):
        return written
    # Whether a shop's goods are shown depends on its level: with another one every entry that was
    # written before is written anew. Read here, so that whoever changes it waits for none of them.
    changed = db.scalar(select(Setting.updated_at).where(Setting.key == LEVEL_TO_PUBLISH))
    soon = _LONG_AGO + timedelta(days=1)
    ids = _oldest(db, min(now, max(changed, soon)) if changed else soon)
    return _unless_all_fail(db, _rebuild_some(db, ids, now), now).written if ids else 0


def last_night(now: datetime) -> datetime:
    """The last time that it was `NIGHT` in Addis Ababa."""
    local = now.astimezone(ADDIS_ABABA)
    begins = datetime.combine(local.date(), NIGHT, ADDIS_ABABA)
    return begins if begins <= local else begins - timedelta(days=1)


def rebuild_at_night(db: Session, now: datetime) -> int:
    """The scheduled `search.rebuild_all` job: every entry anew once a night, a piece at a time, the
    oldest first; whatever the night was too short for goes on in the morning, between everything else.
    Then the products that buyers see and that have no entry, which happens where something was
    forgotten, and when the table is empty."""
    ids = _oldest(db, last_night(now))
    if ids:
        # Also one that failed has had its turn: it comes again tomorrow.
        return _unless_all_fail(db, _rebuild_some(db, ids, now), now).tried
    has_one = exists().where(SearchDocument.product_id == Product.id)
    ids = list(
        db.scalars(
            select(Product.id)
            .where(visibility.shown_to_buyers(), ~has_one)
            .order_by(Product.id)
            .limit(PIECE)
        )
    )
    return _unless_all_fail(db, _rebuild_some(db, ids, now), now).written if ids else 0


def read_soon(db: Session, *which: ColumnElement[bool]) -> None:
    """These entries are written anew within a minute or so: something that many products have in
    common has another name, or another rule holds for them (D-193). Until then they stay as they are."""
    db.execute(
        update(SearchDocument)
        .where(
            SearchDocument.product_id.in_(
                select(SearchDocument.product_id)
                .where(*which)
                .order_by(SearchDocument.product_id)
                .with_for_update()
            )
        )
        .values(updated_at=_LONG_AGO)
        .execution_options(synchronize_session=False)
    )


def read_soon_in_category(db: Session, path: str) -> None:
    """A category has another name: everything in it and below it."""
    read_soon(
        db, or_(SearchDocument.category_path == path, SearchDocument.category_path.startswith(f"{path}/", autoescape=True))
    )  # fmt: skip


def handle_rebuild(db: Session, row: Outbox) -> None:
    """The outbox handler for `search.rebuild`."""
    rebuild_document(db, uuid.UUID(str(row.payload["product_id"])))


# -- queueing --------------------------------------------------------------------


def queue_rebuild(db: Session, product_ids: Iterable[uuid.UUID]) -> None:
    """Rebuild these products' documents once this transaction commits."""
    for product_id in sorted(set(product_ids)):
        db.add(Outbox(topic=TOPIC_REBUILD, payload={"product_id": str(product_id)}))


def products_of_offers(db: Session, offer_ids: Iterable[uuid.UUID]) -> set[uuid.UUID]:
    ids = list(offer_ids)
    if not ids:
        return set()
    return set(
        db.scalars(
            select(ProductVariant.product_id)
            .join(Offer, Offer.variant_id == ProductVariant.id)
            .where(Offer.id.in_(ids))
        )
    )


def queue_for_offers(db: Session, offer_ids: Iterable[uuid.UUID]) -> None:
    """For a bulk statement that changed offers without the ORM seeing it."""
    queue_rebuild(db, products_of_offers(db, offer_ids))


# Which columns of which tables a document is built from. A change to any of
# them, through the ORM, queues a rebuild of the products it touches.
_OFFER_COLUMNS = (
    "status", "price_santim", "condition", "price_confirmed_at", "variant_id", "seller_id",
    "made_to_order_days", "digital_delivery",
)  # fmt: skip
_PRODUCT_COLUMNS = ("status", "category_id", "brand_id", "model", "specs", "merged_into_id")
_VARIANT_COLUMNS = ("is_active", "attribute_values", "model_code", "product_id")
_SELLER_COLUMNS = ("status", "verification_level", "bill_paused_at", "orders_from")
# A picture becoming ready or removed can show or hide its product (D-113).
_IMAGE_COLUMNS = ("status", "kind", "product_id", "public_copies_removed_at")


def _changed(obj: Any, columns: Iterable[str]) -> bool:
    state = inspect(obj)
    return any(state.attrs[name].history.has_changes() for name in columns)


@event.listens_for(Session, "before_flush")
def _queue_search_rebuilds(session: Session, _context: Any, _instances: Any) -> None:
    product_ids: set[uuid.UUID] = set()
    variant_ids: set[uuid.UUID] = set()
    seller_ids: set[uuid.UUID] = set()
    sold_in: set[uuid.UUID] = set()
    for obj in (*session.new, *session.dirty, *session.deleted):
        is_new = obj in session.new
        if isinstance(obj, Offer):
            if obj.variant_id is not None and (is_new or _changed(obj, _OFFER_COLUMNS)):
                variant_ids.add(obj.variant_id)
        elif isinstance(obj, Product):
            # A new product is a draft: it has no document until approved.
            if not is_new and _changed(obj, _PRODUCT_COLUMNS):
                product_ids.add(obj.id)
        elif isinstance(obj, (ProductTranslation, ProductAlias)):
            if obj.product_id is not None:
                product_ids.add(obj.product_id)
        elif isinstance(obj, ProductVariant):
            if obj.product_id is not None and (is_new or _changed(obj, _VARIANT_COLUMNS)):
                product_ids.add(obj.product_id)
        elif isinstance(obj, ProductImage):
            if obj.product_id is not None and not is_new and _changed(obj, _IMAGE_COLUMNS):
                product_ids.add(obj.product_id)
        elif isinstance(obj, Seller) and not is_new and _changed(obj, _SELLER_COLUMNS):
            seller_ids.add(obj.id)
        elif (
            isinstance(obj, SellerOrder)
            and not is_new
            and obj.status == SellerOrderStatus.COMPLETED
            and _changed(obj, ("status",))
        ):
            # How often a product was sold, by completed orders alone, says where it stands (D-193).
            sold_in.add(obj.id)
    if not (product_ids or variant_ids or seller_ids or sold_in):
        return
    with session.no_autoflush:
        if sold_in:
            product_ids.update(
                session.scalars(
                    select(OrderItem.product_id).where(OrderItem.seller_order_id.in_(sold_in))
                )
            )
        if variant_ids:
            product_ids.update(
                session.scalars(
                    select(ProductVariant.product_id).where(ProductVariant.id.in_(variant_ids))
                )
            )
        if seller_ids:
            product_ids.update(
                session.scalars(
                    select(ProductVariant.product_id)
                    .join(Offer, Offer.variant_id == ProductVariant.id)
                    .where(Offer.seller_id.in_(seller_ids), Offer.status != OfferStatus.REMOVED)
                )
            )
    queue_rebuild(session, product_ids)


# -- staff tools and the product-request form (D.8, AD-07) ------------------------


def add_synonym(db: Session, actor: Actor, *, term: str, expansion: str) -> SearchSynonym:
    """Searching `term` also searches `expansion` (AD-07). Audit-logged."""
    term_normalized, expansion_normalized = normalize_text(term), normalize_text(expansion)
    if not term_normalized or not expansion_normalized:
        raise ValidationFailed("synonym_empty", "Both words need letters or digits.")
    if term_normalized == expansion_normalized:
        raise ValidationFailed("synonym_same", "A word cannot be its own synonym.")
    lock_the_list(db)
    if db.scalar(select(SearchSynonym.id).where(SearchSynonym.term_normalized == term_normalized)):
        raise Conflict("synonym_exists", "That word already has a synonym.")
    synonym = SearchSynonym(
        created_at=func.clock_timestamp(),
        term=term.strip(), term_normalized=term_normalized,
        expansion=expansion.strip(), expansion_normalized=expansion_normalized,
    )  # fmt: skip
    db.add(synonym)
    db.flush()
    record_by(
        db, actor, "search.add_synonym", "search_synonym", synonym.id,
        after={"term": term_normalized, "expansion": expansion_normalized},
    )  # fmt: skip
    return synonym


def remove_synonym(db: Session, actor: Actor, synonym_id: uuid.UUID) -> None:
    lock_the_list(db)
    synonym = db.get(SearchSynonym, synonym_id)
    if synonym is None:
        raise NotFound("synonym_not_found", "That synonym was not found.")
    record_by(
        db, actor, "search.remove_synonym", "search_synonym", synonym.id,
        before={"term": synonym.term_normalized, "expansion": synonym.expansion_normalized},
    )  # fmt: skip
    db.delete(synonym)
    db.flush()


def request_product(
    db: Session,
    *,
    query: str,
    note: str | None,
    contact_phone: str | None,
    user_id: uuid.UUID | None,
    ip: str | None = None,
) -> ProductRequest:
    """ "Can't find it? Ask for it" from an empty search (D.8). Catalogue staff
    answer the requests (D-140, `search/requests.py`); nobody is promised an answer."""
    phone = None
    if contact_phone:
        try:
            phone = normalize_phone(contact_phone)
        except InvalidPhoneNumber as exc:
            raise ValidationFailed("phone_invalid", "Enter an Ethiopian mobile number.") from exc
    request = ProductRequest(
        query=query.strip(), wish=wish_of(query), note=note, contact_phone=phone,
        user_id=user_id, asker_hash=asker(user_id=user_id, phone=phone, ip=ip),
    )  # fmt: skip
    db.add(request)
    db.flush()
    return request
