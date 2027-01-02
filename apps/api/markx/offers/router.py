"""Offer routes (blueprint F.5).

`/seller/{seller_id}/offers...`    the seller's own offers, scoped by `require_seller`
`/seller/{seller_id}/listings...`  the shop's own listings of anything legal (D-114)
`/catalog/...`                     what buyers see: ranked offers, store price lists
`/admin/offers/...`                listing moderation, and every shop's own listing
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from sqlalchemy import select

from markx.accounts import telegram_link
from markx.accounts.deps import Principal, SellerContext, require_seller, require_staff
from markx.accounts.permissions import SellerCapability, StaffCapability
from markx.audit.service import record_list_view
from markx.catalog import service as catalog
from markx.catalog.choices import Differs
from markx.catalog.models import ProductStatus, ProductVariant
from markx.catalog.schemas import ProductIn
from markx.core import ratelimit, settings_store
from markx.core.errors import Conflict
from markx.core.http import Db
from markx.core.paging import more
from markx.core.schemas import ApiModel, IdempotencyKey
from markx.images import selectors as image_selectors
from markx.images import service as images
from markx.images.schemas import ImageOut
from markx.inside import links
from markx.offers import digital, listings, price_list, reminders, selectors, service
from markx.offers.schemas import (
    CheckInIn,
    CheckInOut,
    ChoicesIn,
    CountsIn,
    DashboardOut,
    DigitalLinkIn,
    HeldOfferOut,
    ListingIn,
    ListingUpdateIn,
    ModerationIn,
    OfferIn,
    OfferStatusOut,
    OfferUpdateIn,
    PhotoColourIn,
    PriceHistoryOut,
    PriceListGroupOut,
    PriceListItemOut,
    PriceListLeftOutOut,
    ProductOffersOut,
    SellerListingDetailOut,
    SellerListingOut,
    SellerOfferDetailOut,
    SellerOfferOut,
    ShopPriceListOut,
    ShopsToCallOut,
    StaffListingOut,
    StockIn,
)
from markx.offers.sizes import Size
from markx.sellers.models import SellerStatus

router = APIRouter(prefix="/seller/{seller_id}", tags=["seller: offers"])
public_router = APIRouter(prefix="/catalog", tags=["catalog"])
admin_router = APIRouter(prefix="/admin/offers", tags=["admin: offers"])

AnyMember = Annotated[SellerContext, Depends(require_seller())]
OfferManager = Annotated[SellerContext, Depends(require_seller(SellerCapability.MANAGE_OFFERS))]
Proposer = Annotated[SellerContext, Depends(require_seller(SellerCapability.PROPOSE_PRODUCTS))]
# Takes a listing down and lifts the hold again.
# PROVISIONAL (F-07, D-083): every role that may take a listing down (super
# administrator, operations, catalogue) may also lift the hold, with a reason;
# read the audit log for `offer.staff_restore` now and then.
#   The engineer's guess at the founder's request; THE FOUNDER MUST CONFIRM OR
#   CHANGE IT BEFORE MARKX GOES LIVE.
ListingModerator = Annotated[Principal, Depends(require_staff(StaffCapability.MODERATE_LISTINGS))]

LangQuery = Annotated[str, Query(pattern="^(am|en)$")]
PUBLIC_CACHE = "public, max-age=30"


def _detail(db: Db, context: SellerContext, offer_id: uuid.UUID, lang: str) -> SellerOfferDetailOut:
    return SellerOfferDetailOut.model_validate(
        selectors.seller_offer_detail(db, context.seller.id, offer_id, lang)
    )


# -- seller ----------------------------------------------------------------------


@router.get("/dashboard", response_model=DashboardOut)
def dashboard(context: AnyMember, db: Db) -> DashboardOut:
    return DashboardOut(**selectors.seller_dashboard(db, context.seller.id))


@router.get("/offers", response_model=list[SellerOfferOut])
def list_offers(
    context: AnyMember,
    db: Db,
    status: Literal["active", "paused", "stale", "removed"] | None = None,
    after: uuid.UUID | None = None,
    before: uuid.UUID | None = None,
    newest_first: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    lang: LangQuery = "am",
) -> list[SellerOfferOut]:
    """The shop's offers: oldest first, on from the offer `after`; or with
    `newest_first` the newest first, on from the offer `before` (D-124)."""
    rows = selectors.seller_offers(
        db, context.seller.id, lang,
        status=status, after=after, before=before, newest_first=newest_first, limit=limit,
    )  # fmt: skip
    return [SellerOfferOut.model_validate(row) for row in rows]


@router.post("/offers", response_model=SellerOfferDetailOut, status_code=201)
def create_offer(
    body: OfferIn, context: OfferManager, request: Request, db: Db, lang: LangQuery = "am"
) -> SellerOfferDetailOut:
    ratelimit.hit(f"offer-create:{context.seller.id}", 300, timedelta(hours=1))
    offer = service.create_offer(
        db, context.principal.actor(request), context.seller,
        service.OfferInput(**body.model_dump()),
    )  # fmt: skip
    return _detail(db, context, offer.id, lang)


@router.get("/price-list", response_model=ShopPriceListOut)
def channel_price_list(
    context: AnyMember,
    db: Db,
    list_lang: LangQuery = "am",
    category: Annotated[str | None, Query(max_length=80)] = None,
    lang: LangQuery = "am",
) -> ShopPriceListOut:
    """The price list for the shop's own channel (S-10, D-188): what a buyer can order now, at the
    price of its page. `list_lang` is the language of the list, `lang` that of its reader;
    `category` leaves only the products of one category (its slug)."""
    made = price_list.make(db, context.seller, list_lang, category=category, reader=lang)
    bot = links.bot_of(db)
    there = (
        price_list.for_telegram(
            db, context.seller, list_lang, category=category, reader=lang, bot=bot
        )
        if made.text is not None and bot is not None
        else None
    )
    user = context.principal.user
    connected = telegram_link.linking_available() and user.telegram_id is not None
    return ShopPriceListOut(
        text=made.text,
        shown=made.shown,
        more=made.more,
        never=made.never,
        reason=made.why,
        words=made.why_words,
        groups=[PriceListGroupOut(slug=g.slug, name=g.name, count=g.count) for g in made.groups],
        left_out=[
            PriceListLeftOutOut(
                offer_id=one.offer_id,
                product_id=one.product_id,
                name=one.name,
                details=one.details,
                reason=one.code,
                words=one.words,
                is_own_listing=one.is_own_listing,
                offers_before=uuid.UUID(int=one.offer_id.int + 1),
            )
            for one in made.left_out
        ],
        bot=telegram_link.bot_username() if connected else None,
        text_for_telegram=there.text if there is not None else None,
        digital_not_in_telegram=there is not None and len(there.left_out) > len(made.left_out),
    )


# Declared before `/offers/{offer_id}` so "check-in" is not read as an id.
@router.post("/offers/check-in", response_model=CheckInOut)
def check_in(body: CheckInIn, context: OfferManager, request: Request, db: Db) -> CheckInOut:
    """One tap: "my prices and stock are still right" (S-08)."""
    confirmed = service.confirm_offers(
        db, context.principal.actor(request), context.seller, body.offer_ids
    )
    return CheckInOut(confirmed=confirmed)


@router.get("/offers/{offer_id}", response_model=SellerOfferDetailOut)
def read_offer(
    offer_id: uuid.UUID, context: AnyMember, db: Db, lang: LangQuery = "am"
) -> SellerOfferDetailOut:
    return _detail(db, context, offer_id, lang)


@router.patch("/offers/{offer_id}", response_model=SellerOfferDetailOut)
def update_offer(
    offer_id: uuid.UUID,
    body: OfferUpdateIn,
    context: OfferManager,
    request: Request,
    db: Db,
    lang: LangQuery = "am",
) -> SellerOfferDetailOut:
    # How many one order may take is changed only where it was sent: null takes the limit away (D-215).
    most = {"most_per_order"} - body.model_fields_set
    service.update_offer(
        db,
        context.principal.actor(request),
        context.seller,
        offer_id,
        **body.model_dump(exclude=most),
    )
    return _detail(db, context, offer_id, lang)


@router.put("/offers/{offer_id}/stock", response_model=SellerOfferDetailOut)
def set_stock(
    offer_id: uuid.UUID,
    body: StockIn,
    context: OfferManager,
    request: Request,
    db: Db,
    lang: LangQuery = "am",
) -> SellerOfferDetailOut:
    service.set_stock(
        db, context.principal.actor(request), context.seller, offer_id,
        on_hand=body.on_hand, low_stock_threshold=body.low_stock_threshold,
    )  # fmt: skip
    return _detail(db, context, offer_id, lang)


@router.post("/offers/{offer_id}/pause", response_model=SellerOfferDetailOut)
def pause_offer(
    offer_id: uuid.UUID, context: OfferManager, request: Request, db: Db, lang: LangQuery = "am"
) -> SellerOfferDetailOut:
    service.pause_offer(db, context.principal.actor(request), context.seller, offer_id)
    return _detail(db, context, offer_id, lang)


@router.post("/offers/{offer_id}/resume", response_model=SellerOfferDetailOut)
def resume_offer(
    offer_id: uuid.UUID, context: OfferManager, request: Request, db: Db, lang: LangQuery = "am"
) -> SellerOfferDetailOut:
    service.resume_offer(db, context.principal.actor(request), context.seller, offer_id)
    return _detail(db, context, offer_id, lang)


@router.delete("/offers/{offer_id}", response_model=SellerOfferDetailOut)
def remove_offer(
    offer_id: uuid.UUID, context: OfferManager, request: Request, db: Db, lang: LangQuery = "am"
) -> SellerOfferDetailOut:
    service.remove_offer(db, context.principal.actor(request), context.seller, offer_id)
    return _detail(db, context, offer_id, lang)


# -- product proposals (S-05) ------------------------------------------------------


class ProposalOut(ApiModel):
    id: uuid.UUID
    slug: str
    status: str


def _proposal_body(product: str) -> ProductIn:
    try:
        return ProductIn.model_validate_json(product)
    except ValidationError as exc:
        # The same answer as any invalid body: field paths, never the values.
        raise RequestValidationError(
            [{**error, "loc": ("body", "product", *error["loc"])} for error in exc.errors()]
        ) from exc


@router.post("/product-proposals", response_model=ProposalOut, status_code=201)
def propose_product(
    context: Proposer,
    request: Request,
    db: Db,
    response: Response,
    product: Annotated[str, Form(max_length=50_000)],
    photos: Annotated[list[UploadFile] | None, File()] = None,
    idempotency_key: Annotated[IdempotencyKey | None, Form()] = None,
) -> ProposalOut:
    """A seller proposes a product missing from the catalogue, with at least
    one photo of it (D-113): `product` holds the same fields as a staff
    member's new product, as JSON; `photos` one file each. It is shown to
    nobody until catalogue staff approve it or merge it into an existing one,
    and the photos become its catalogue pictures. 201 the first time; 200
    with the same suggestion when the same `idempotency_key` is sent again
    (D-128)."""
    body = _proposal_body(product)
    if idempotency_key is not None:
        # Before anything else: whatever has changed since, it has arrived.
        before = catalog.proposal_sent_before(db, context.seller.id, idempotency_key)
        if before is not None:
            response.status_code = 200
            return ProposalOut(id=before.id, slug=before.slug, status=before.status)
    if context.seller.status != SellerStatus.ACTIVE:
        raise Conflict(
            "seller_not_active", "Your store must be approved and active to propose products."
        )
    ratelimit.hit(f"product-proposal:{context.seller.id}", 30, timedelta(hours=1))
    # One byte past the limit is enough to know a file is too large.
    most = settings_store.get_int(db, "images.max_upload_bytes") + 1
    uploads = [photo.file.read(most) for photo in photos or []]
    images.require_proposal_photos(db, uploads)
    proposal = catalog.create_product(
        db, context.principal.actor(request),
        category_id=body.category_id, name_am=body.name_am, name_en=body.name_en,
        description_am=body.description_am, description_en=body.description_en,
        brand_id=body.brand_id, model=body.model, specs=body.specs,
        variants=[
            catalog.VariantInput(attribute_values=v.attribute_values, model_code=v.model_code)
            for v in body.variants
        ],
        # Whatever the body says, a seller's product is a proposal.
        status=ProductStatus.PENDING_REVIEW,
        proposed_by_seller_id=context.seller.id,
        proposal_key=idempotency_key,
    )  # fmt: skip
    images.add_proposal_photos(db, context.principal.actor(request), proposal, uploads)
    return ProposalOut(id=proposal.id, slug=proposal.slug, status=proposal.status)


# -- a shop's own listings (D-114) ------------------------------------------------

LISTINGS_PER_HOUR = 60  # PROVISIONAL P-114-6
LISTING_PHOTOS_PER_HOUR = 120  # PROVISIONAL P-114-6: photos added to listings, per shop


def _listing_body(listing: str) -> ListingIn:
    try:
        return ListingIn.model_validate_json(listing)
    except ValidationError as exc:
        # The same answer as any invalid body: field paths, never the values.
        raise RequestValidationError(
            [{**error, "loc": ("body", "listing", *error["loc"])} for error in exc.errors()]
        ) from exc


def _differs(body: ListingIn | ChoicesIn) -> list[Differs]:
    return [Differs(one.kind, one.name or "") for one in body.differs_in]


def _sizes(body: ListingIn | ChoicesIn) -> list[Size]:
    return [Size(one.words, one.quantity, one.price_santim) for one in body.choices]


def _listing(
    db: Db, context: SellerContext, product_id: uuid.UUID, lang: str
) -> SellerListingDetailOut:
    return SellerListingDetailOut.model_validate(
        selectors.seller_listing_detail(
            db, context.seller.id, product_id, lang, context.member.user_id
        )
    )


@router.get("/listings", response_model=list[SellerListingOut])
def list_listings(
    context: AnyMember,
    db: Db,
    before: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    lang: LangQuery = "am",
    idempotency_key: Annotated[IdempotencyKey | None, Query()] = None,
) -> list[SellerListingOut]:
    """The shop's own listings, newest first. With `idempotency_key` only the one that was
    sent with it: a page whose answer was lost asks so whether it arrived (D-147)."""
    rows = selectors.seller_listings(
        db, context.seller.id, lang, context.member.user_id,
        before=before, limit=limit, key=idempotency_key,
    )  # fmt: skip
    return [SellerListingOut.model_validate(row) for row in rows]


@router.post("/listings", response_model=SellerListingDetailOut, status_code=201)
def create_listing(
    context: OfferManager,
    request: Request,
    db: Db,
    response: Response,
    listing: Annotated[str, Form(max_length=50_000)],
    photos: Annotated[list[UploadFile] | None, File()] = None,
    idempotency_key: Annotated[IdempotencyKey | None, Form()] = None,
    lang: LangQuery = "am",
) -> SellerListingDetailOut:
    """List anything legal in a few steps (D-114): `listing` holds the
    fields as JSON, `photos` one file each (at least one). The listing goes
    live at once, moderated afterwards (PROVISIONAL P-114-4); a listing that
    names a banned item is refused (`restricted_goods`). 201 the first time; 200
    with the listing as it is now when the same `idempotency_key` is sent again,
    whatever else is sent with it (D-147)."""
    body = _listing_body(listing)
    if idempotency_key is not None:
        # Before anything else: whatever has changed since, it has arrived.
        arrived = catalog.listing_sent_before(db, context.seller.id, idempotency_key)
        if arrived is not None:
            response.status_code = 200
            return _listing(db, context, arrived.id, lang)
    ratelimit.hit(f"listing-create:{context.seller.id}", LISTINGS_PER_HOUR, timedelta(hours=1))
    # One byte past the limit is enough to know a file is too large.
    most = settings_store.get_int(db, "images.max_upload_bytes") + 1
    uploads = [photo.file.read(most) for photo in photos or []]
    fields = body.model_dump(exclude={"accepts_banned_list", "differs_in", "choices"})
    offer = listings.create_listing(
        db, context.principal.actor(request), context.seller,
        listings.ListingInput(
            **fields, key=idempotency_key, differs_in=_differs(body), choices=_sizes(body)
        ),
        uploads,
    )  # fmt: skip
    product_id = db.scalar(
        select(ProductVariant.product_id).where(ProductVariant.id == offer.variant_id)
    )
    assert product_id is not None
    return _listing(db, context, product_id, lang)


@router.get("/listings/{product_id}", response_model=SellerListingDetailOut)
def read_listing(
    product_id: uuid.UUID, context: AnyMember, db: Db, lang: LangQuery = "am"
) -> SellerListingDetailOut:
    return _listing(db, context, product_id, lang)


@router.patch("/listings/{product_id}", response_model=SellerListingDetailOut)
def update_listing(
    product_id: uuid.UUID,
    body: ListingUpdateIn,
    context: OfferManager,
    request: Request,
    db: Db,
    lang: LangQuery = "am",
) -> SellerListingDetailOut:
    """Change the listing's words, the handmade mark or "made to order".
    The banned-items check runs on the new words too."""
    sent = body.model_fields_set
    listings.update_listing(
        db, context.principal.actor(request), context.seller, product_id,
        listings.ListingChanges(fields=frozenset(sent), **body.model_dump(include=sent)),
    )  # fmt: skip
    return _listing(db, context, product_id, lang)


@router.put("/listings/{product_id}/choices", response_model=SellerListingDetailOut)
def set_listing_choices(
    product_id: uuid.UUID,
    body: ChoicesIn,
    context: OfferManager,
    request: Request,
    db: Db,
    lang: LangQuery = "am",
) -> SellerListingDetailOut:
    """The sizes and colours of the shop's own product (D-209), each with its pieces and, where it has
    one, a price of its own. The product keeps its link, photos, reviews and orders."""
    listings.set_choices(
        db, context.principal.actor(request), context.seller, product_id,
        differs_in=_differs(body), choices=_sizes(body), quantity=body.quantity,
        price_santim=body.price_santim,
    )  # fmt: skip
    return _listing(db, context, product_id, lang)


@router.put("/listings/{product_id}/counts", response_model=SellerListingDetailOut)
def count_listing_choices(
    product_id: uuid.UUID,
    body: CountsIn,
    context: OfferManager,
    request: Request,
    db: Db,
    lang: LangQuery = "am",
) -> SellerListingDetailOut:
    """How many of each size are in the shop now (D-209). All of these numbers are kept, or none:
    `stock_below_reserved` says with `offer_id` which one is smaller than what orders hold."""
    listings.count_choices(
        db, context.principal.actor(request), context.seller, product_id,
        {one.offer_id: one.on_hand for one in body.counts},
    )  # fmt: skip
    return _listing(db, context, product_id, lang)


@router.put(
    "/listings/{product_id}/photos/{image_id}/colour", response_model=SellerListingDetailOut
)
def set_listing_photo_colour(
    product_id: uuid.UUID,
    image_id: uuid.UUID,
    body: PhotoColourIn,
    context: OfferManager,
    db: Db,
    lang: LangQuery = "am",
) -> SellerListingDetailOut:
    """The colour that a photo shows (D-209)."""
    service.require_trading(context.seller)
    images.set_listing_photo_colour(db, context.seller.id, product_id, image_id, body.colour)
    return _listing(db, context, product_id, lang)


@router.post("/listings/{product_id}/photos", response_model=ImageOut, status_code=202)
def add_listing_photo(
    product_id: uuid.UUID,
    context: OfferManager,
    request: Request,
    db: Db,
    file: Annotated[UploadFile, File()],
) -> ImageOut:
    """Another photo of the shop's own listing, after its others."""
    ratelimit.hit(
        f"image-upload:listing:{context.seller.id}", LISTING_PHOTOS_PER_HOUR, timedelta(hours=1)
    )
    service.require_trading(context.seller)
    most = settings_store.get_int(db, "images.max_upload_bytes") + 1
    image = images.add_listing_photo(
        db, context.principal.actor(request), context.seller.id, product_id, file.file.read(most)
    )
    return ImageOut.model_validate(image_selectors.one(image))


DIGITAL_FILES_PER_HOUR = 30  # PROVISIONAL P-115-6: digital files added or replaced, per shop


@router.post("/listings/{product_id}/digital-file", response_model=SellerListingDetailOut)
def set_listing_digital_file(
    product_id: uuid.UUID,
    context: OfferManager,
    request: Request,
    db: Db,
    file: Annotated[UploadFile, File()],
    lang: LangQuery = "am",
) -> SellerListingDetailOut:
    """The file a digital file listing sells (D-115): a photo, a PDF, an EPUB
    e-book or an MP3, up to 20 MB, kept privately. The first file puts the
    listing on sale; a later one replaces it for orders released from then on."""
    ratelimit.hit(f"digital-file:{context.seller.id}", DIGITAL_FILES_PER_HOUR, timedelta(hours=1))
    # One byte past the limit is enough to know a file is too large.
    data = file.file.read(digital.DIGITAL_FILE_MAX_BYTES + 1)
    listings.set_listing_file(
        db, context.principal.actor(request), context.seller, product_id, data, file.filename
    )
    return _listing(db, context, product_id, lang)


@router.put("/listings/{product_id}/digital-link", response_model=SellerListingDetailOut)
def set_listing_digital_link(
    product_id: uuid.UUID,
    body: DigitalLinkIn,
    context: OfferManager,
    request: Request,
    db: Db,
    lang: LangQuery = "am",
) -> SellerListingDetailOut:
    """A new download link for a digital link listing (D-115), for orders
    released from then on."""
    listings.set_listing_link(
        db, context.principal.actor(request), context.seller, product_id, body.link
    )
    return _listing(db, context, product_id, lang)


@router.post(
    "/listings/{product_id}/photos/{image_id}/remove", response_model=SellerListingDetailOut
)
def remove_listing_photo(
    product_id: uuid.UUID,
    image_id: uuid.UUID,
    context: OfferManager,
    request: Request,
    db: Db,
    lang: LangQuery = "am",
) -> SellerListingDetailOut:
    """Take one photo down; never the last one (a buyer always sees a photo, D-113)."""
    images.remove_listing_photo(
        db, context.principal.actor(request), context.seller.id, product_id, image_id
    )
    return _listing(db, context, product_id, lang)


@router.post("/listings/{product_id}/end", response_model=SellerListingDetailOut)
def end_listing(
    product_id: uuid.UUID, context: OfferManager, request: Request, db: Db, lang: LangQuery = "am"
) -> SellerListingDetailOut:
    """Stop selling it: the listing leaves search and its page. Orders
    already placed go on as before."""
    listings.end_listing(db, context.principal.actor(request), context.seller, product_id)
    return _listing(db, context, product_id, lang)


# -- public ----------------------------------------------------------------------

# The buyer's place: a part of Addis Ababa, or another town (D-180).
ZoneQuery = Annotated[str | None, Query(pattern=r"^[a-z][a-z0-9_]{1,59}$")]


@public_router.get("/products/{slug}/offers", response_model=ProductOffersOut)
def product_offers(
    slug: str,
    db: Db,
    response: Response,
    zone: ZoneQuery = None,
    variant_id: uuid.UUID | None = None,
) -> ProductOffersOut:
    """Every seller's live offer for a product, ranked for the buyer's zone,
    of one version or, without `variant_id`, of all of them. `is_default`
    marks the best offer of each version that can be ordered now."""
    response.headers["Cache-Control"] = PUBLIC_CACHE
    return ProductOffersOut.model_validate(
        selectors.product_offers(db, slug, zone_code=zone, variant_id=variant_id)
    )


@public_router.get("/products/{slug}/price-history", response_model=PriceHistoryOut)
def product_price_history(
    slug: str, db: Db, response: Response, variant_id: uuid.UUID | None = None
) -> PriceHistoryOut:
    """The price-history chart of one version (C-21): for each condition, the
    lowest price of the offers on sale today, day by day over the last
    `days` days, from the price changes recorded. Without `variant_id`, the
    product's first active version."""
    response.headers["Cache-Control"] = PUBLIC_CACHE
    return PriceHistoryOut.model_validate(selectors.price_history(db, slug, variant_id=variant_id))


@public_router.get("/stores/{slug}/offers", response_model=list[PriceListItemOut])
def store_price_list(
    slug: str,
    db: Db,
    response: Response,
    lang: LangQuery = "am",
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    zone: ZoneQuery = None,
) -> list[PriceListItemOut]:
    """With `zone`, the place where the goods should go: the price and the days of the delivery
    there, and what comes there first (D-180)."""
    response.headers["Cache-Control"] = PUBLIC_CACHE
    return [
        PriceListItemOut.model_validate(row)
        for row in selectors.store_price_list(db, slug, lang, limit=limit, zone_code=zone)
    ]


# -- staff -----------------------------------------------------------------------


@admin_router.get("/held", response_model=list[HeldOfferOut])
def list_held_offers(
    _: ListingModerator,
    db: Db,
    before: uuid.UUID | None = None,
    limit: Annotated[int, more()] = 50,
    lang: LangQuery = "am",
) -> list[HeldOfferOut]:
    """Listings under a staff takedown, newest first, with the reason given."""
    rows = selectors.held_offers(db, lang, before=before, limit=limit)
    return [HeldOfferOut.model_validate(row) for row in rows]


@admin_router.get("/shops-to-call", response_model=ShopsToCallOut)
def shops_to_call(
    staff: Annotated[Principal, Depends(require_staff(StaffCapability.HANDLE_CASES))],
    request: Request, db: Db, limit: Annotated[int | None, more()] = None,
) -> ShopsToCallOut:  # fmt: skip
    """The shops whose products are hidden or soon will be because nobody confirmed
    their prices (D-139), that let orders or questions pass (D-171, D-172), or whose goods are often
    wrong (D-189), and how to reach them. Who opened it is written down, once an
    hour. Staff call; only the shop confirms a price. `limit`: so many for each of these reasons."""
    record_list_view(db, staff.actor(request), "shops_to_call")
    return ShopsToCallOut.model_validate(
        reminders.shops_to_call(db, datetime.now(UTC), shown=limit)
    )


@admin_router.get("/listings", response_model=list[StaffListingOut])
def list_shop_listings(
    staff: ListingModerator,
    db: Db,
    before: uuid.UUID | None = None,
    limit: Annotated[int, more()] = 50,
    lang: LangQuery = "en",
) -> list[StaffListingOut]:
    """Every shop's own listing, newest first (D-114), with its open
    reports: listings go live at once and are moderated afterwards
    (PROVISIONAL P-114-4). Take one down with `/{offer_id}/remove`."""
    rows = selectors.staff_listings(db, lang, staff.user.id, before=before, limit=limit)
    return [StaffListingOut.model_validate(row) for row in rows]


@admin_router.post("/{offer_id}/remove", response_model=OfferStatusOut)
def staff_remove_offer(
    offer_id: uuid.UUID, body: ModerationIn, staff: ListingModerator, request: Request, db: Db
) -> OfferStatusOut:
    offer = service.staff_remove_offer(db, staff.actor(request), offer_id, reason=body.reason)
    return OfferStatusOut.model_validate(offer)


@admin_router.post("/{offer_id}/restore", response_model=OfferStatusOut)
def staff_restore_offer(
    offer_id: uuid.UUID, body: ModerationIn, staff: ListingModerator, request: Request, db: Db
) -> OfferStatusOut:
    """Lift a takedown, so the seller may list the item again."""
    offer = service.staff_restore_offer(db, staff.actor(request), offer_id, reason=body.reason)
    return OfferStatusOut.model_validate(offer)
