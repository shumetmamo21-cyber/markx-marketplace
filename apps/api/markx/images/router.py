"""Picture routes (blueprint F.6, D.5, S-06, C-16, AD-03; D-062).

`/catalog/products/{slug}/images`                          a product page's pictures
`/admin/catalog/products/{id}/images`                      catalogue pictures (staff)
`/admin/catalog/products/{id}/images/order`                their order (staff, D-113)
`/admin/catalog/images/{id}/remove`                        take a picture down (staff)
`/seller/{seller_id}/products/{id}/photos`                 a store's real photos
`/me/orders/.../problem/photos`, `/seller/.../problem/photos`,
`/admin/orders/seller-orders/{id}/problem/photos`          evidence for a problem
`/cards/products/{slug}.jpg`, `/cards/stores/{slug}.jpg`    the picture of a link that is sent (D-141)
`/problem-photos/{id}/content`                             one evidence photo, by signed link
`/me/addresses/{id}/gate-photo`                            the buyer's gate photo (C-08)
`/seller/{seller_id}/orders/{id}/gate-photo`               its link, while the shop delivers
`/gate-photos/{id}/content`                                one gate photo, by signed link
`/media/{key}`                                             public files, laptop and tests only
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Path, Query, Request, Response, UploadFile

from markx.accounts.deps import (
    CurrentPrincipal,
    Principal,
    SellerContext,
    require_seller,
    require_staff,
)
from markx.accounts.permissions import SellerCapability, StaffCapability
from markx.accounts.router import _address_out
from markx.accounts.schemas import AddressOut
from markx.core import ratelimit, settings_store
from markx.core.errors import NotFound
from markx.core.http import Db, client_ip
from markx.core.schemas import IdempotencyKey
from markx.core.storage import PUBLIC_FILE_CACHE, StoredFileMissing, get_public_storage
from markx.images import cards, gate_photos, selectors, service
from markx.images.schemas import (
    GatePhotoLinkOut,
    ImageOrderIn,
    ImageOut,
    ProblemPhotoOut,
    ProductImagesOut,
    RemoveImageIn,
)
from markx.orders.router import Buyer, _guests_order

public_router = APIRouter(tags=["catalog"])
# PROVISIONAL (P-141-2): a chat asks once for each link, and everybody's from a few
# addresses; drawing one costs a little work.
CARDS_PER_MINUTE = 240
admin_router = APIRouter(prefix="/admin", tags=["admin: pictures"])
seller_router = APIRouter(prefix="/seller/{seller_id}", tags=["seller: pictures"])
buyer_router = APIRouter(tags=["orders"])
media_router = APIRouter(tags=["dev"])

Curator = Annotated[Principal, Depends(require_staff(StaffCapability.CURATE_CATALOGUE))]
ListingModerator = Annotated[Principal, Depends(require_staff(StaffCapability.MODERATE_LISTINGS))]
CaseHandler = Annotated[Principal, Depends(require_staff(StaffCapability.HANDLE_CASES))]
OfferManager = Annotated[SellerContext, Depends(require_seller(SellerCapability.MANAGE_OFFERS))]
OrderHandler = Annotated[SellerContext, Depends(require_seller(SellerCapability.HANDLE_ORDERS))]
Slug = Annotated[str, Path(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=120)]
UPLOADS_PER_HOUR = 60


def _read(db: Db, file: UploadFile) -> bytes:
    # One byte past the limit is enough to know the file is too large,
    # without holding an arbitrarily large upload in memory.
    return file.file.read(settings_store.get_int(db, "images.max_upload_bytes") + 1)


# -- public ------------------------------------------------------------------------------


@public_router.get("/catalog/products/{slug}/images", response_model=ProductImagesOut)
def product_images(slug: Slug, response: Response, db: Db) -> ProductImagesOut:
    """Ready pictures only. Catalogue pictures in their order, then real
    photos from stores that may publish, each with its store."""
    response.headers["Cache-Control"] = "public, max-age=60"
    return ProductImagesOut.model_validate(selectors.public_images(db, slug))


# -- staff ------------------------------------------------------------------------------


@admin_router.get("/catalog/products/{product_id}/images", response_model=list[ImageOut])
def staff_product_images(product_id: uuid.UUID, staff: ListingModerator, db: Db) -> list[ImageOut]:
    """Every picture of a product in every state, for moderation (AD-03)."""
    return [
        ImageOut.model_validate(row)
        for row in selectors.staff_images(db, product_id, staff.user.id)
    ]


@admin_router.post(
    "/catalog/products/{product_id}/images", response_model=ImageOut, status_code=202
)
def add_catalogue_image(
    product_id: uuid.UUID,
    staff: Curator,
    request: Request,
    db: Db,
    file: Annotated[UploadFile, File()],
    position: Annotated[int | None, Form(ge=0, le=100)] = None,
) -> ImageOut:
    """Accepted for processing: the picture is `processing` until the worker
    has rendered it, then `ready`. Without a position it goes after the
    product's other pictures (D-113)."""
    ratelimit.hit(f"image-upload:staff:{staff.user.id}", UPLOADS_PER_HOUR * 5, timedelta(hours=1))
    image = service.add_catalogue_image(
        db, staff.actor(request), product_id, _read(db, file), position=position
    )
    return ImageOut.model_validate(selectors.one(image))


@admin_router.put("/catalog/products/{product_id}/images/order", response_model=list[ImageOut])
def reorder_catalogue_images(
    product_id: uuid.UUID, body: ImageOrderIn, staff: Curator, request: Request, db: Db
) -> list[ImageOut]:
    """Put a product's catalogue pictures in a new order (D-113). The first
    is the one a buyer sees on the product card. Every catalogue picture not
    removed is named once."""
    images = service.reorder_catalogue_images(db, staff.actor(request), product_id, body.image_ids)
    return [ImageOut.model_validate(selectors.one(image)) for image in images]


@admin_router.post("/catalog/images/{image_id}/remove", response_model=ImageOut)
def remove_image(
    image_id: uuid.UUID, body: RemoveImageIn, staff: ListingModerator, request: Request, db: Db
) -> ImageOut:
    """Take a catalogue picture or a seller's photo down, with a reason (AD-03)."""
    image = service.remove_image(db, staff.actor(request), image_id, reason=body.reason)
    return ImageOut.model_validate(selectors.one(image))


@admin_router.get(
    "/orders/seller-orders/{seller_order_id}/problem/photos", response_model=list[ProblemPhotoOut]
)
def staff_problem_photos(
    seller_order_id: uuid.UUID, staff: CaseHandler, request: Request, db: Db
) -> list[ProblemPhotoOut]:
    """The evidence both sides added, each with a link for this member of staff."""
    return [
        ProblemPhotoOut.model_validate(row)
        for row in service.staff_problem_photos(db, staff.actor(request), seller_order_id)
    ]


# -- sellers ----------------------------------------------------------------------------


@seller_router.get("/products/{product_id}/photos", response_model=list[ImageOut])
def seller_photos(product_id: uuid.UUID, context: OfferManager, db: Db) -> list[ImageOut]:
    """This store's own photos of one product, in every state."""
    return [
        ImageOut.model_validate(row)
        for row in selectors.seller_images(
            db, context.seller.id, product_id, context.member.user_id
        )
    ]


@seller_router.post("/products/{product_id}/photos", response_model=ImageOut, status_code=202)
def add_seller_photo(
    product_id: uuid.UUID,
    context: OfferManager,
    request: Request,
    db: Db,
    file: Annotated[UploadFile, File()],
) -> ImageOut:
    """A real photo of a product this store has an offer for (D.5, S-06)."""
    ratelimit.hit(f"image-upload:seller:{context.seller.id}", UPLOADS_PER_HOUR, timedelta(hours=1))
    image = service.add_real_photo(
        db, context.principal.actor(request), context.seller, context.member, product_id,
        _read(db, file),
    )  # fmt: skip
    return ImageOut.model_validate(selectors.one(image))


@seller_router.post("/photos/{image_id}/withdraw", response_model=ImageOut)
def withdraw_seller_photo(
    image_id: uuid.UUID, context: OfferManager, request: Request, db: Db
) -> ImageOut:
    image = service.withdraw_real_photo(
        db, context.principal.actor(request), context.seller, context.member, image_id
    )
    return ImageOut.model_validate(selectors.one(image))


@seller_router.get("/orders/{seller_order_id}/problem/photos", response_model=list[ProblemPhotoOut])
def seller_problem_photos(
    seller_order_id: uuid.UUID, context: OrderHandler, db: Db
) -> list[ProblemPhotoOut]:
    return [
        ProblemPhotoOut.model_validate(row)
        for row in service.seller_problem_photos(
            db, context.seller, context.member, seller_order_id
        )
    ]


@seller_router.post(
    "/orders/{seller_order_id}/problem/photos", response_model=ProblemPhotoOut, status_code=201
)
def add_seller_problem_photo(
    seller_order_id: uuid.UUID,
    context: OrderHandler,
    request: Request,
    db: Db,
    file: Annotated[UploadFile, File()],
    idempotency_key: Annotated[IdempotencyKey | None, Form()] = None,
) -> ProblemPhotoOut:
    """The seller's evidence on a reported problem, while it is open. The
    same `idempotency_key` sent again is the same photo (D-128)."""
    ratelimit.hit(f"image-upload:seller:{context.seller.id}", UPLOADS_PER_HOUR, timedelta(hours=1))
    photo = service.seller_add_problem_photo(
        db, context.principal.actor(request), context.seller, context.member, seller_order_id,
        _read(db, file), idempotency_key,
    )  # fmt: skip
    (row,) = [
        r
        for r in service.seller_problem_photos(db, context.seller, context.member, seller_order_id)
        if r["id"] == photo.id
    ]
    return ProblemPhotoOut.model_validate(row)


# -- buyers -----------------------------------------------------------------------------


@buyer_router.get(
    "/me/orders/{order_id}/seller-orders/{seller_order_id}/problem/photos",
    response_model=list[ProblemPhotoOut],
)
def my_problem_photos(
    order_id: uuid.UUID, seller_order_id: uuid.UUID, buyer: Buyer, db: Db
) -> list[ProblemPhotoOut]:
    return [
        ProblemPhotoOut.model_validate(row)
        for row in service.buyer_problem_photos(db, buyer.user, order_id, seller_order_id)
    ]


@buyer_router.post(
    "/me/orders/{order_id}/seller-orders/{seller_order_id}/problem/photos",
    response_model=ProblemPhotoOut,
    status_code=201,
)
def add_my_problem_photo(
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    buyer: Buyer,
    request: Request,
    db: Db,
    file: Annotated[UploadFile, File()],
    idempotency_key: Annotated[IdempotencyKey | None, Form()] = None,
) -> ProblemPhotoOut:
    """The buyer's photo evidence on their own open problem (C-16). The same
    `idempotency_key` sent again is the same photo (D-128)."""
    ratelimit.hit(f"image-upload:buyer:{buyer.user.id}", 20, timedelta(hours=1))
    photo = service.buyer_add_problem_photo(
        db, buyer.actor(request), buyer.user, order_id, seller_order_id, _read(db, file),
        idempotency_key,
    )  # fmt: skip
    (row,) = [
        r
        for r in service.buyer_problem_photos(db, buyer.user, order_id, seller_order_id)
        if r["id"] == photo.id
    ]
    return ProblemPhotoOut.model_validate(row)


GUEST_PHOTOS_PER_HOUR = 20


@buyer_router.get(
    "/track/{order_id}/seller-orders/{seller_order_id}/problem/photos",
    response_model=list[ProblemPhotoOut],
)
def guest_problem_photos(
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    response: Response,
    db: Db,
    expires: Annotated[int, Query(ge=0)],
    signature: Annotated[str, Query(min_length=20, max_length=64)],
) -> list[ProblemPhotoOut]:
    """The photos of a problem on a guest's order, by the order's own link (D-176)."""
    response.headers["Cache-Control"] = "no-store"
    return [
        ProblemPhotoOut.model_validate(row)
        for row in service.guest_problem_photos(
            db, order_id, seller_order_id, expires=expires, signature=signature
        )
    ]


@buyer_router.post(
    "/track/{order_id}/seller-orders/{seller_order_id}/problem/photos",
    response_model=ProblemPhotoOut,
    status_code=201,
)
def add_guest_problem_photo(
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    db: Db,
    file: Annotated[UploadFile, File()],
    expires: Annotated[int, Query(ge=0)],
    signature: Annotated[str, Query(min_length=20, max_length=64)],
    idempotency_key: Annotated[IdempotencyKey | None, Form()] = None,
) -> ProblemPhotoOut:
    """A guest's photo of what is wrong, as with an account (D-176)."""
    ratelimit.hit(f"image-upload:guest:{order_id}", GUEST_PHOTOS_PER_HOUR, timedelta(hours=1))
    photo = service.guest_add_problem_photo(
        db, order_id, seller_order_id, _read(db, file), idempotency_key, expires=expires,
        signature=signature,
    )  # fmt: skip
    (row,) = [
        r
        for r in service.guest_problem_photos(
            db, order_id, seller_order_id, expires=expires, signature=signature
        )
        if r["id"] == photo.id
    ]
    return ProblemPhotoOut.model_validate(row)


def _photo(data: bytes) -> Response:
    return Response(
        content=data,
        media_type="image/webp",
        headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": "inline",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


@buyer_router.get("/track/{order_id}/problem-photos/{photo_id}/content")
def read_guest_problem_photo(
    order_id: uuid.UUID,
    photo_id: uuid.UUID,
    db: Db,
    expires: Annotated[int, Query(ge=0)],
    signature: Annotated[str, Query(min_length=20, max_length=64)],
) -> Response:
    _guests_order(db, order_id, expires, signature)
    return _photo(service.open_guest_problem_photo(db, order_id, photo_id))


@buyer_router.get("/problem-photos/{photo_id}/content")
def read_problem_photo(
    photo_id: uuid.UUID,
    principal: CurrentPrincipal,
    request: Request,
    db: Db,
    expires: Annotated[int, Query(ge=0)],
    signature: Annotated[str, Query(min_length=20, max_length=64)],
) -> Response:
    """The photo behind a signed link. The link alone is not enough: the same
    person it was issued to must be signed in, and still be allowed."""
    data = service.open_problem_photo(
        db, principal.actor(request), photo_id, expires=expires, signature=signature,
        staff_role=principal.staff.role if principal.is_staff_session and principal.staff else None,
    )  # fmt: skip
    return _photo(data)


@buyer_router.get("/taken-down-pictures/{image_id}")
def read_taken_down_picture(
    image_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: Db,
    expires: Annotated[int, Query(ge=0)],
    signature: Annotated[str, Query(min_length=20, max_length=64)],
) -> Response:
    """A photo of a listing that MarkX staff took down (D-137), which has no public
    copy meanwhile: for staff and for its own shop, behind a link of five minutes
    that works only for the person it was made for."""
    data, content_type = service.open_taken_down_picture(
        db, principal.user.id, image_id, expires=expires, signature=signature,
        staff_role=principal.staff.role if principal.is_staff_session and principal.staff else None,
    )  # fmt: skip
    return Response(content=data, media_type=content_type, headers=_PRIVATE_IMAGE_HEADERS)


# -- gate photos (C-08; D-107) -----------------------------------------------------------

# PROVISIONAL (P-107-4, D-107): a buyer may send this many gate photos an hour.
GATE_PHOTOS_PER_HOUR = 20
_PRIVATE_IMAGE_HEADERS = {
    "Cache-Control": "private, no-store",
    "Content-Disposition": "inline",
    "Content-Security-Policy": "default-src 'none'; sandbox",
}


@buyer_router.post("/me/addresses/{address_id}/gate-photo", response_model=AddressOut)
def set_my_gate_photo(
    address_id: uuid.UUID,
    buyer: Buyer,
    request: Request,
    db: Db,
    file: Annotated[UploadFile, File()],
) -> AddressOut:
    """A photo of the gate on one of the buyer's own addresses (a JPEG, PNG or
    WebP as `file`), replacing any earlier one. Kept privately, without its
    metadata; only the buyer and the shop delivering an order there see it."""
    ratelimit.hit(f"gate-photo:buyer:{buyer.user.id}", GATE_PHOTOS_PER_HOUR, timedelta(hours=1))
    address = gate_photos.set_gate_photo(
        db, buyer.actor(request), buyer.user.id, address_id, _read(db, file)
    )
    return _address_out(db, address)


@buyer_router.delete("/me/addresses/{address_id}/gate-photo", response_model=AddressOut)
def remove_my_gate_photo(
    address_id: uuid.UUID, buyer: Buyer, request: Request, db: Db
) -> AddressOut:
    """The address no longer has a gate photo. An order already placed with
    it keeps showing it to the shop delivering that order."""
    address = gate_photos.remove_gate_photo(db, buyer.actor(request), buyer.user.id, address_id)
    return _address_out(db, address)


ContactHandler = Annotated[
    SellerContext, Depends(require_seller(SellerCapability.SEE_BUYER_CONTACT))
]


@seller_router.get("/orders/{seller_order_id}/gate-photo", response_model=GatePhotoLinkOut)
def seller_order_gate_photo(
    seller_order_id: uuid.UUID, context: ContactHandler, db: Db
) -> GatePhotoLinkOut:
    """A five-minute link to the buyer's gate photo, for the roles that see
    buyers' contacts, while this shop delivers the order to the door
    (`has_gate_photo` on the order says when). `gate_photo_not_available`
    otherwise."""
    return GatePhotoLinkOut.model_validate(
        gate_photos.shop_link(db, context.seller.id, context.member, seller_order_id)
    )


@buyer_router.get("/gate-photos/{photo_id}/content")
def read_gate_photo(
    photo_id: uuid.UUID,
    principal: CurrentPrincipal,
    request: Request,
    db: Db,
    expires: Annotated[int, Query(ge=0)],
    signature: Annotated[str, Query(min_length=20, max_length=64)],
    seller_order: uuid.UUID | None = None,
) -> Response:
    """The photo behind a signed link: the same person it was issued to must
    be signed in, and still be allowed. Never for a staff session."""
    data = gate_photos.open_gate_photo(
        db, principal.actor(request), photo_id, seller_order_id=seller_order, expires=expires,
        signature=signature, staff_session=principal.is_staff_session,
    )  # fmt: skip
    return Response(content=data, media_type="image/webp", headers=_PRIVATE_IMAGE_HEADERS)


# -- public files on a laptop -------------------------------------------------------------


@media_router.get("/media/{key:path}")
def media(key: str) -> Response:
    """Rendered product pictures, served by the API on a laptop and in tests
    only. A real server serves them from the CDN's cookieless domain (F.6)."""
    if not key.endswith(".webp"):
        raise NotFound("media_not_found", "That file was not found.")
    try:
        data = get_public_storage().get(key)
    except (StoredFileMissing, ValueError) as exc:
        raise NotFound("media_not_found", "That file was not found.") from exc
    return Response(
        content=data,
        media_type="image/webp",
        headers={
            "Cache-Control": PUBLIC_FILE_CACHE,
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


# -- the picture of a link that somebody sends (D-141) --------------------------------------


def _card(picture: bytes) -> Response:
    return Response(
        picture, media_type="image/jpeg",
        # Made for a chat, and nothing for a search engine's list of pictures.
        headers={"Cache-Control": PUBLIC_FILE_CACHE, "X-Content-Type-Options": "nosniff",
                 "X-Robots-Tag": "noindex"},
    )  # fmt: skip


def _throttle_cards(request: Request) -> None:
    ratelimit.hit(
        f"cards:ip:{client_ip(request) or 'unknown'}", CARDS_PER_MINUTE, timedelta(minutes=1)
    )


CardSlug = Annotated[str, Path(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=120)]


@public_router.get("/cards/products/{slug}.jpg", response_class=Response)
def product_card(slug: CardSlug, request: Request, db: Db) -> Response:
    """A product's photo for a chat; none for a product that buyers do not see."""
    _throttle_cards(request)
    return _card(cards.product_card(db, slug))


@public_router.get("/cards/stores/{slug}.jpg", response_class=Response)
def store_card(slug: CardSlug, request: Request, db: Db) -> Response:
    """A shop's own picture for a chat, while the shop trades and has one."""
    _throttle_cards(request)
    return _card(cards.store_card(db, slug))
