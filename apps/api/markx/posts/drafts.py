"""The drafts that a shop's own posts became (D-210): what is missing, what the shop says, and putting
them up.

**Nothing goes on sale before somebody of the shop has pressed it**, and then by the same way as from the
form (`offers/listings.create_listing`): the same checks of the photo, of what is never sold, of used
goods, of the shop itself. Pictures take a second each, so the press only says that it is wanted, and the
worker puts one product up after the other; the page shows how far it is. A post is put up once, however
often it is pressed: its own id is the number of the form (D-147).
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, exists, select
from sqlalchemy.orm import Session

from markx.accounts.deps import seller_membership
from markx.accounts.permissions import SellerCapability
from markx.audit.service import Actor, record_by
from markx.catalog import service as catalog
from markx.catalog.choices import CHOICES_MAX, Differs, Kind
from markx.catalog.models import Category, ProductVariant
from markx.catalog.units import Unit
from markx.core.errors import AppError, Conflict, NotFound, PermissionDenied
from markx.core.ethiopic import detect_script
from markx.core.security import constant_time_equal, sign
from markx.core.storage import StorageUnavailable, StoredFileMissing, get_private_storage
from markx.offers import listings, sizes
from markx.offers.models import Condition
from markx.posts import channels, photos
from markx.posts.models import (
    BroughtChannel,
    BroughtPhoto,
    BroughtPost,
    BroughtTerms,
    ChannelState,
    PhotoState,
    PostState,
)
from markx.posts.reading import TITLE_MAX, Ask, words_ref
from markx.sellers.models import Seller

logger = logging.getLogger("markx.posts")

# PROVISIONAL (P-210-6): a draft that nobody touches goes after so long.
DRAFT_DAYS = 30
# One turn of the worker.
SECONDS_IN_A_TURN = 3.0
PAGE = 30


@dataclass(frozen=True, slots=True)
class ForAll:
    """What a shop says once for all its posts."""

    pieces: int | None = None
    condition: str | None = None
    made_to_order_days: int | None = None
    delivers_by_seller_rider: bool = True
    delivers_by_partner_courier: bool = False
    offers_shop_collection: bool = True
    own_town_only: bool = False
    own: bool = False


_KEPT = (
    "pieces", "condition", "made_to_order_days", "delivers_by_seller_rider",
    "delivers_by_partner_courier", "offers_shop_collection", "own_town_only",
)  # fmt: skip


def terms(db: Session, seller_id: uuid.UUID) -> ForAll:
    row = db.get(BroughtTerms, seller_id)
    if row is None:
        return ForAll()
    return ForAll(
        **{key: row.for_all[key] for key in _KEPT if key in row.for_all}, own=row.own_at is not None
    )


def set_terms(db: Session, actor: Actor, seller_id: uuid.UUID, said: ForAll) -> ForAll:
    row = db.get(BroughtTerms, seller_id, with_for_update=True)
    if row is None:
        row = BroughtTerms(seller_id=seller_id)
        db.add(row)
    row.for_all = {key: getattr(said, key) for key in _KEPT}
    if said.own and row.own_at is None:
        row.own_at, row.own_by = datetime.now(UTC), actor.user_id
        record_by(db, actor, "brought_posts.own", "seller", seller_id)
    db.flush()
    return terms(db, seller_id)


# -- one draft as it stands now ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Draft:
    """What MarkX read, with what the shop wrote over it."""

    title: str
    description: str
    price_santim: int | None
    # What the price is for, and what is counted (D-215).
    unit: str
    category_id: uuid.UUID | None
    condition: str | None
    pieces: int | None
    sizes: list[str]
    colours: list[str]
    missing: list[str]


def _said(post: BroughtPost, key: str) -> Any:
    return post.said[key] if key in post.said else post.read.get(key)


def category_ids(db: Session) -> dict[str, uuid.UUID]:
    return {
        row.slug: row.id
        for row in db.execute(select(Category.slug, Category.id).where(Category.is_active))
    }


def as_draft(
    post: BroughtPost, photos_: Sequence[BroughtPhoto], for_all: ForAll,
    categories: dict[str, uuid.UUID], stopped: dict[int, Any],
) -> Draft:  # fmt: skip
    asks = {Ask(one) for one in post.read.get("asks", ())}
    said = post.said
    price = _said(post, "price_santim")
    category = (
        uuid.UUID(said["category_id"]) if said.get("category_id")
        else categories.get(str(post.read.get("category")))
    )  # fmt: skip
    condition = _said(post, "condition") or for_all.condition
    pieces = said["pieces"] if said.get("pieces") is not None else for_all.pieces
    title = str(_said(post, "title") or "")
    of_sizes = list(_said(post, "sizes") or ())
    of_colours = list(_said(post, "colours") or ())
    missing: list[str] = []
    if not title:
        missing.append("title")
    if price is None:
        missing.append("prices" if asks & {Ask.PRICES, Ask.PRICE_UNCLEAR} else "price")
    if category is None:
        missing.append("category")
    if not said.get("looked"):
        # Whoever has changed the draft has seen these.
        missing += [one.value for one in (Ask.SEVERAL, Ask.SOLD) if one in asks]
    if not photos_:
        missing.append("photo")
    elif any(photo.state == PhotoState.FAILED for photo in photos_):
        missing.append("photo_failed")
    # What is said once for all is asked once, above the drafts, and not at each of them; nothing goes up
    # before it is said (`put_up`).
    if max(len(of_sizes), 1) * max(len(of_colours), 1) > CHOICES_MAX:
        missing.append("choices_too_many")
    if for_all.own and condition is None:
        missing.append("condition")
    if for_all.own and pieces is None and for_all.made_to_order_days is None:
        missing.append("pieces")
    channel = stopped.get(post.channel_id) if post.channel_id is not None else None
    if channel is not None:
        missing.append("channel_held" if channel.state == ChannelState.HELD else "channel_refused")
    return Draft(
        title=title, description=str(_said(post, "description") or ""), price_santim=price,
        unit=str(_said(post, "unit") or Unit.PIECE), category_id=category, condition=condition, pieces=pieces,
        sizes=of_sizes, colours=of_colours, missing=missing,
    )  # fmt: skip


def _photos_of(db: Session, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, list[BroughtPhoto]]:
    found: dict[uuid.UUID, list[BroughtPhoto]] = {}
    for photo in db.scalars(
        select(BroughtPhoto)
        .where(BroughtPhoto.post_id.in_(list(ids)))
        .order_by(BroughtPhoto.post_id, BroughtPhoto.position)
    ):
        found.setdefault(photo.post_id, []).append(photo)
    return found


def _signature(photo_id: uuid.UUID, viewer: uuid.UUID, expires: int) -> str:
    return sign("brought-photo-link", str(photo_id), str(viewer), str(expires), length=43)


def _link(photo: BroughtPhoto, viewer: uuid.UUID) -> dict[str, Any]:
    # The same address for a while, so that a browser shows again what it has.
    now = int(datetime.now(UTC).timestamp())
    expires = now - now % photos.LINK_SECONDS + 2 * photos.LINK_SECONDS
    return {
        "id": photo.id,
        "state": photo.state,
        "url": (
            f"/api/v1/brought-photos/{photo.id}?expires={expires}"
            f"&signature={_signature(photo.id, viewer, expires)}"
            if photo.state == PhotoState.READY
            else None
        ),
    }


def open_photo(
    db: Session, viewer: uuid.UUID, photo_id: uuid.UUID, *, expires: int, signature: str
) -> bytes:
    invalid = PermissionDenied("photo_link_invalid", "This link is not valid any more.")
    now = int(datetime.now(UTC).timestamp())
    if (
        not constant_time_equal(signature, _signature(photo_id, viewer, expires))
        or not now <= expires <= now + 2 * photos.LINK_SECONDS
    ):
        raise invalid
    row = db.execute(
        select(BroughtPhoto.small_key, BroughtPost.seller_id)
        .join(BroughtPost, BroughtPost.id == BroughtPhoto.post_id)
        .where(BroughtPhoto.id == photo_id)
    ).first()
    gone = NotFound("photo_not_found", "That photo was not found.")
    if row is None or row.small_key is None:
        # The link was right, for this very person: the draft has become a product meanwhile, or went, while
        # the page that showed it was still fetching its photos (D-214). Nothing is refused to anybody.
        raise gone
    try:
        seller_membership(db, viewer, row.seller_id, SellerCapability.MANAGE_OFFERS)
    except AppError:
        raise invalid from None
    try:
        return get_private_storage().get(row.small_key)
    except StoredFileMissing:
        # Unless the draft went in this very moment, somebody has lost a file: the log says so.
        logger.warning("the small photo %s of a draft is not in the store", photo_id)
        raise gone from None


def page(
    db: Session, seller_id: uuid.UUID, viewer: uuid.UUID, *,
    only: str | None = None, offset: int = 0,
) -> dict[str, Any]:  # fmt: skip
    """All drafts of a shop, the newest first, and how many of them are complete. A shop has a few
    hundred at the most (P-210-3), so what is missing is worked out and not kept."""
    for_all, categories = terms(db, seller_id), category_ids(db)
    held = channels.stopped(db, seller_id)
    posts = list(
        db.scalars(
            select(BroughtPost)
            .where(BroughtPost.seller_id == seller_id, BroughtPost.state != PostState.LISTED)
            .order_by(BroughtPost.created_at.desc(), BroughtPost.id)
        )
    )
    of_post = _photos_of(db, [post.id for post in posts])
    drafts = [
        (post, as_draft(post, of_post.get(post.id, []), for_all, categories, held))
        for post in posts
    ]
    counts = {
        "all": len(drafts),
        "ready": sum(
            1 for post, one in drafts if post.state == PostState.DRAFT and not one.missing
        ),
        "need": sum(1 for post, one in drafts if post.state == PostState.DRAFT and one.missing),
        "wanted": sum(1 for post, _ in drafts if post.state == PostState.WANTED),
    }
    if only == "need":
        drafts = [(post, one) for post, one in drafts if one.missing or post.problem]
    elif only == "ready":
        drafts = [(post, one) for post, one in drafts if not one.missing]
    return {
        "counts": counts,
        "more": len(drafts) > offset + PAGE,
        "for_all": asdict(for_all),
        "held_channels": [row.title or row.name or "" for row in held.values()],
        "drafts": [
            _out(post, one, of_post.get(post.id, []), viewer, categories)
            for post, one in drafts[offset : offset + PAGE]
        ],
    }


def _out(
    post: BroughtPost, one: Draft, photos_: list[BroughtPhoto], viewer: uuid.UUID,
    categories: dict[str, uuid.UUID],
) -> dict[str, Any]:  # fmt: skip
    return {
        "id": post.id, "state": post.state, "title": one.title, "description": one.description,
        "price_santim": one.price_santim, "prices": post.read.get("prices", []),
        "unit": one.unit,
        "category_id": one.category_id,
        "categories": [
            categories[slug] for slug in post.read.get("categories", []) if slug in categories
        ],
        "condition": one.condition, "pieces": one.pieces, "sizes": one.sizes, "colours": one.colours,
        "left_out": post.read.get("left_out", []), "words": post.words, "missing": one.missing,
        "problem": post.problem, "photos": [_link(photo, viewer) for photo in photos_],
        "goes_on": post.touched_at + timedelta(days=DRAFT_DAYS),
    }  # fmt: skip


def one_draft(
    db: Session, seller_id: uuid.UUID, viewer: uuid.UUID, post_id: uuid.UUID
) -> dict[str, Any]:
    post = _own(db, seller_id, post_id)
    photos_, categories = _photos_of(db, [post.id]).get(post.id, []), category_ids(db)
    draft = as_draft(
        post, photos_, terms(db, seller_id), categories, channels.stopped(db, seller_id)
    )
    return _out(post, draft, photos_, viewer, categories)


def _own(
    db: Session, seller_id: uuid.UUID, post_id: uuid.UUID, *, lock: bool = False
) -> BroughtPost:
    query = select(BroughtPost).where(
        BroughtPost.id == post_id, BroughtPost.seller_id == seller_id,
        BroughtPost.state != PostState.LISTED,
    )  # fmt: skip
    post = db.scalar(query.with_for_update() if lock else query)
    if post is None:
        raise NotFound("draft_not_found", "That draft is not there any more.")
    return post


# -- what the shop does with them ---------------------------------------------------------------------


def change(
    db: Session, seller_id: uuid.UUID, post_id: uuid.UUID, said: dict[str, Any]
) -> BroughtPost:
    """`said`: only what the shop wrote. Whatever it is, the shop has looked at the draft."""
    post = _own(db, seller_id, post_id, lock=True)
    if post.state == PostState.WANTED:
        raise Conflict("draft_goes_up", "This one is being put up now.")
    values = {
        key: str(value) if isinstance(value, uuid.UUID) else value for key, value in said.items()
    }
    post.said = {**post.said, **values, "looked": True}
    post.problem, post.touched_at = None, datetime.now(UTC)
    db.flush()
    return post


def throw_away(db: Session, seller_id: uuid.UUID, ids: Sequence[uuid.UUID]) -> int:
    rows = list(
        db.scalars(
            select(BroughtPost)
            .where(
                BroughtPost.seller_id == seller_id, BroughtPost.id.in_(ids),
                BroughtPost.state == PostState.DRAFT,
            )
            .with_for_update()
        )
    )  # fmt: skip
    return _delete(db, rows)


def _delete(db: Session, posts: Sequence[BroughtPost]) -> int:
    ids = [post.id for post in posts]
    keys = [
        key
        for row in db.execute(
            # One that the worker fetches at this moment: its files are known only after it.
            select(BroughtPhoto.file_key, BroughtPhoto.small_key)
            .where(BroughtPhoto.post_id.in_(ids))
            .order_by(BroughtPhoto.id)
            .with_for_update()
        )
        for key in row
    ]
    db.execute(delete(BroughtPost).where(BroughtPost.id.in_(ids)))
    photos.forget_files(db, keys)
    db.flush()
    return len(ids)


def _own_photo(
    db: Session, seller_id: uuid.UUID, post_id: uuid.UUID, photo_id: uuid.UUID
) -> tuple[BroughtPost, BroughtPhoto]:
    post = _own(db, seller_id, post_id, lock=True)
    photo = db.scalar(
        select(BroughtPhoto)
        .where(BroughtPhoto.id == photo_id, BroughtPhoto.post_id == post.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if photo is None or post.state == PostState.WANTED:
        raise NotFound("photo_not_found", "That photo was not found.")
    return post, photo


def photo_again(db: Session, seller_id: uuid.UUID, post_id: uuid.UUID, photo_id: uuid.UUID) -> None:
    post, photo = _own_photo(db, seller_id, post_id, photo_id)
    if photo.state == PhotoState.FAILED:
        photos.again(photo, datetime.now(UTC))
        post.touched_at = datetime.now(UTC)
        db.flush()


def leave_out_photo(
    db: Session, seller_id: uuid.UUID, post_id: uuid.UUID, photo_id: uuid.UUID
) -> None:
    post, photo = _own_photo(db, seller_id, post_id, photo_id)
    keys = [photo.file_key, photo.small_key]
    db.delete(photo)
    post.touched_at = datetime.now(UTC)
    photos.forget_files(db, keys)
    db.flush()


def put_up(
    db: Session, actor: Actor, seller: Seller, ids: Sequence[uuid.UUID] | None
) -> dict[str, int]:
    """Every draft that is complete, or those that are named. Returns how many go up, and how many of
    the named ones still need something."""
    for_all = terms(db, seller.id)
    if not for_all.own:
        raise Conflict(
            "posts_own_first", "Say first that the posts and the photos are your shop's own."
        )
    categories, held = category_ids(db), channels.stopped(db, seller.id)
    query = select(BroughtPost).where(
        BroughtPost.seller_id == seller.id, BroughtPost.state == PostState.DRAFT
    )
    if ids is not None:
        query = query.where(BroughtPost.id.in_(ids))
    posts = list(
        db.scalars(query.order_by(BroughtPost.created_at, BroughtPost.id).with_for_update())
    )
    of_post = _photos_of(db, [post.id for post in posts])
    now, up, need = datetime.now(UTC), 0, 0
    for post in posts:
        if as_draft(post, of_post.get(post.id, []), for_all, categories, held).missing:
            need += 1
            continue
        post.state, post.wanted_at, post.touched_at = PostState.WANTED.value, now, now
        post.problem, post.user_id = None, actor.user_id
        up += 1
    db.flush()
    return {"up": up, "need": need}


# -- the worker puts them up --------------------------------------------------------------------------


def put_up_wanted(db: Session, now: datetime) -> int:
    """The scheduled `posts.put_up` job. Returns how many it dealt with: then it is due again at once,
    after the messages that wait."""
    until, done = time.monotonic() + SECONDS_IN_A_TURN, 0
    while time.monotonic() < until:
        post = db.scalar(
            select(BroughtPost)
            .where(BroughtPost.state == PostState.WANTED, BroughtPost.wanted_at <= now)
            .order_by(BroughtPost.wanted_at, BroughtPost.created_at, BroughtPost.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if post is None:
            break
        of_it = _photos_of(db, [post.id]).get(post.id, [])
        if any(photo.state == PhotoState.WAITING for photo in of_it):
            # Its photos are still on their way: behind those that are complete.
            post.wanted_at = now + timedelta(seconds=20)
            db.flush()
            continue
        try:
            with db.begin_nested():
                _put_up_one(db, post, of_it)
        except StorageUnavailable:
            # Nothing can be put up now. What was done in this turn holds; the others wait a minute.
            logger.warning("the storage is away: what a shop puts up waits")
            db.refresh(post)
            post.wanted_at = now + timedelta(minutes=1)
            db.flush()
            break
        except StoredFileMissing:
            # Its photos are asked for again from the draft; nothing else waits for them.
            logger.warning("a photo of a draft is gone", extra={"post_id": str(post.id)})
            photos.forget_files(db, [key for one in of_it for key in (one.file_key, one.small_key)])
            for photo in of_it:
                db.refresh(photo)
                photo.state, photo.file_key, photo.small_key = PhotoState.FAILED.value, None, None
            _back(db, post, None)
        except AppError as exc:
            _back(
                db, post,
                {"code": exc.code, "message": exc.message, "details": exc.details or {}},
            )  # fmt: skip
        except Exception:
            # One that cannot be put up stops no other shop's.
            logger.exception("a draft could not be put up", extra={"post_id": str(post.id)})
            _back(db, post, {"code": "unknown", "message": "Something went wrong.", "details": {}})
        done += 1
    return done


def _back(db: Session, post: BroughtPost, problem: dict[str, Any] | None) -> None:
    """It is a draft again, and says why."""
    db.refresh(post)
    post.state, post.wanted_at, post.problem = PostState.DRAFT.value, None, problem
    db.flush()


def _put_up_one(db: Session, post: BroughtPost, of_it: list[BroughtPhoto]) -> None:
    if post.user_id is None:
        raise PermissionDenied("permission_denied", "Your role in this store does not allow this.")
    # Whoever pressed it may have left the team since.
    _, seller = seller_membership(db, post.user_id, post.seller_id, SellerCapability.MANAGE_OFFERS)
    actor = Actor(type="user", user_id=post.user_id)
    for_all = terms(db, seller.id)
    draft = as_draft(post, of_it, for_all, category_ids(db), channels.stopped(db, seller.id))
    if draft.missing:
        raise Conflict(
            "draft_not_complete", "Something is missing.", details={"missing": draft.missing}
        )
    store = get_private_storage()
    pictures = [store.get(photo.file_key) for photo in of_it if photo.file_key is not None]
    key = f"post-{post.id.hex}"
    product = catalog.listing_sent_before(db, seller.id, key)
    product_id = product.id if product is not None else None
    if product_id is None:
        offer = listings.create_listing(
            db, actor, seller, _as_listing(draft, for_all, key), pictures
        )
        product_id = db.scalar(
            select(ProductVariant.product_id).where(ProductVariant.id == offer.variant_id)
        )
    keys = [name for photo in of_it for name in (photo.file_key, photo.small_key)]
    db.execute(delete(BroughtPhoto).where(BroughtPhoto.post_id == post.id))
    post.state, post.product_id, post.wanted_at = PostState.LISTED.value, product_id, None
    # Its words go; whether the same come once more can still be told.
    post.read, post.words, post.said, post.problem = {"of": words_ref(post.words)}, "", {}, None
    photos.forget_files(db, keys)
    db.flush()


def _as_listing(draft: Draft, for_all: ForAll, key: str) -> listings.ListingInput:
    assert draft.category_id is not None
    assert draft.price_santim is not None
    assert draft.condition is not None
    title = draft.title[:TITLE_MAX]
    description = draft.description or title
    amharic = detect_script(f"{title} {description}") == "ethiopic"
    to_order = for_all.made_to_order_days if draft.condition == Condition.NEW else None
    pieces = draft.pieces or 0
    ways: list[Differs] = []
    if draft.sizes:
        ways.append(Differs(Kind.SIZE))
    if draft.colours:
        ways.append(Differs(Kind.COLOUR))
    each_size, each_colour = [[one] for one in draft.sizes], [[one] for one in draft.colours]
    rows = [[*size, *colour] for size in each_size or [[]] for colour in each_colour or [[]]]
    rows = rows if ways else []
    return listings.ListingInput(
        category_id=draft.category_id, condition=draft.condition, price_santim=draft.price_santim,
        quantity=0 if ways or to_order is not None else pieces, made_to_order_days=to_order,
        title_am=title if amharic else None, title_en=None if amharic else title,
        description_am=description if amharic else None,
        description_en=None if amharic else description,
        delivers_by_seller_rider=for_all.delivers_by_seller_rider,
        delivers_by_partner_courier=for_all.delivers_by_partner_courier,
        offers_shop_collection=for_all.offers_shop_collection, own_town_only=for_all.own_town_only,
        unit=draft.unit, key=key, differs_in=ways,
        choices=[sizes.Size(words=words, quantity=None if to_order is not None else pieces) for words in rows],
    )  # fmt: skip


# -- what nobody touches goes -------------------------------------------------------------------------


def prune(db: Session, now: datetime) -> int:
    """The scheduled `posts.prune` job, some at a time until none is left. A draft that waits for staff to
    decide about its channel waits as long as they do."""
    from markx.posts import arriving

    arriving.forget_choice(db, now)
    old = list(
        db.scalars(
            select(BroughtPost)
            .where(
                BroughtPost.state == PostState.DRAFT,
                BroughtPost.touched_at < now - timedelta(days=DRAFT_DAYS),
                ~exists().where(
                    BroughtChannel.seller_id == BroughtPost.seller_id,
                    BroughtChannel.channel_id == BroughtPost.channel_id,
                    BroughtChannel.state == ChannelState.HELD,
                ),
            )
            .limit(200)
            .with_for_update(skip_locked=True)
        )
    )
    return _delete(db, old)
