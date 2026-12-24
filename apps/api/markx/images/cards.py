"""The picture of a link that somebody sends (D-141).

A chat (Telegram, WhatsApp, Facebook) shows a card for a link: the page's name and one
picture. For a product it is its first public photo, for a shop its own picture, on
MarkX's white, in the measure those chats show large (1200 × 630), as a JPEG, which
every one of them reads. No price and no other word stands on it: a card stays as it was
when the link was sent (PROVISIONAL P-141-1).

A product that buyers do not see or that is off sale because nobody confirmed its price,
and a shop that does not trade, have none. Nothing is
stored: the card is drawn from the public copy when a chat asks for it, and may be
remembered as long as the photo itself (D-137).
"""

from __future__ import annotations

import io

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.catalog import visibility
from markx.catalog.models import Product
from markx.core.errors import NotFound
from markx.core.storage import StoredFileMissing, get_public_storage
from markx.images.selectors import first_main_keys
from markx.sellers.logos import logo_file
from markx.sellers.models import Seller, SellerStatus, Store

WIDTH, HEIGHT = 1200, 630
# White around the picture, so that a chat that rounds the corners cuts nothing off.
ROOM = 36
# A shop's picture is small (256 pixels at most): not blown up beyond this.
LOGO_SIDE = 420
QUALITY = 82
_WHITE = (255, 255, 255)


def draw(picture: bytes, *, side: int | None = None) -> bytes:
    """The picture in the middle of a white card, whole."""
    try:
        with Image.open(io.BytesIO(picture)) as opened:
            image = opened.convert("RGBA")
    except (OSError, ValueError, Image.DecompressionBombError):
        raise _none() from None  # a damaged file is no picture
    wide, high = WIDTH - 2 * ROOM, HEIGHT - 2 * ROOM
    if side is not None:
        wide = high = min(side, high)
    scale = min(wide / image.width, high / image.height)
    size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
    image = image.resize(size, Image.Resampling.LANCZOS)
    card = Image.new("RGB", (WIDTH, HEIGHT), _WHITE)
    card.paste(image, ((WIDTH - size[0]) // 2, (HEIGHT - size[1]) // 2), image)
    out = io.BytesIO()
    card.save(out, "JPEG", quality=QUALITY, optimize=True, progressive=True)
    return out.getvalue()


def _read(key: str) -> bytes:
    try:
        return get_public_storage().get(key)
    except StoredFileMissing:
        raise _none() from None


def _none() -> NotFound:
    return NotFound("card_not_found", "There is no picture for that link.")


def product_card(db: Session, slug: str) -> bytes:
    product_id = db.scalar(select(Product.id).where(Product.slug == slug, visibility.on_a_card()))
    if product_id is None:
        raise _none()
    key = first_main_keys(db, [product_id]).get(product_id)
    if key is None:
        raise _none()
    return draw(_read(key))


def store_card(db: Session, slug: str) -> bytes:
    key = db.scalar(
        select(Store.logo_key)
        .join(Seller, Seller.id == Store.seller_id)
        .where(
            Store.slug == slug,
            Seller.status == SellerStatus.ACTIVE,
            Store.logo_public_copy_removed_at.is_(None),
        )
    )
    if key is None:
        raise _none()
    return draw(_read(logo_file(key)), side=LOGO_SIDE)
