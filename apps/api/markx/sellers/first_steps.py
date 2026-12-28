"""What a shop that was just approved does first (D-147).

The steps, each on a page that exists for it: a first product with a photo; the shop's
picture and address; its opening hours (D-171); outside Addis Ababa, where it sends, because
until it says so people can only fetch its goods (D-180); Telegram, so that no order is missed; and the
shop's sign with its QR code (S-10). Nobody ticks them: each is asked of what is there. The box
goes when all are done, or when the shop closes it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from markx.accounts.models import User
from markx.accounts.permissions import SellerCapability, seller_can
from markx.accounts.telegram_link import linking_available
from markx.catalog.models import ImageKind, ImageStatus, ProductImage, ProductVariant
from markx.delivery.models import ShopDelivery, Town
from markx.offers.models import Offer
from markx.sellers import selectors
from markx.sellers.models import Seller, SellerMember, SellerRole, SellerStatus, Store

StepKey = Literal["product", "shop", "hours", "delivery", "telegram", "sign"]


@dataclass(frozen=True, slots=True)
class Step:
    key: StepKey
    done: bool


def _has_a_product_with_a_photo(db: Session, seller: Seller) -> bool:
    """Also one that is paused by now: the step was done. A photo that is still being made
    ready counts; one that could not be read does not."""
    return bool(
        db.scalar(
            select(
                exists().where(
                    Offer.seller_id == seller.id,
                    ProductVariant.id == Offer.variant_id,
                    ProductImage.product_id == ProductVariant.product_id,
                    ProductImage.kind == ImageKind.CATALOGUE.value,
                    ProductImage.status.in_(
                        (ImageStatus.PROCESSING.value, ImageStatus.READY.value)
                    ),
                )
            )
        )
    )


def _hears_of_orders(db: Session, seller: Seller) -> bool:
    """Somebody who may answer this shop's orders gets them in Telegram."""
    roles = [role.value for role in SellerRole if seller_can(role, SellerCapability.HANDLE_ORDERS)]
    return bool(
        db.scalar(
            select(
                exists().where(
                    SellerMember.seller_id == seller.id,
                    SellerMember.is_active,
                    SellerMember.role.in_(roles),
                    User.id == SellerMember.user_id,
                    User.telegram_id.is_not(None),
                )
            )
        )
    )


def left(db: Session, seller: Seller, store: Store) -> list[Step]:
    """The steps of a shop that may sell, done and not done; none once all are done, once
    the shop closed the box, or while it may not sell."""
    if seller.status != SellerStatus.ACTIVE or store.first_steps_closed_at is not None:
        return []
    steps = [
        Step("product", _has_a_product_with_a_photo(db, seller)),
        Step(
            "shop",
            store.logo_key is not None and bool(seller.shop_address.strip()),
        ),
        # Said by the shop itself; those it began with are not its own yet (D-171).
        Step("hours", store.hours_said_at is not None),
    ]
    if not db.get_one(Town, seller.town_id).markx_prices:
        steps.append(Step("delivery", db.get(ShopDelivery, seller.id) is not None))
    if linking_available():
        steps.append(Step("telegram", _hears_of_orders(db, seller)))
    if selectors.public_store(db, store.slug) is not None:
        # Its page can be opened by now, so a printed code leads somewhere (S-10).
        steps.append(Step("sign", store.sign_taken_at is not None))
    return [] if all(step.done for step in steps) else steps


def note(store: Store, what: Literal["sign_taken", "closed"]) -> None:
    """Said by the site: the shop took its sign, or closed the box. Said again, it stays."""
    now = datetime.now(UTC)
    if what == "sign_taken":
        store.sign_taken_at = store.sign_taken_at or now
    else:
        store.first_steps_closed_at = store.first_steps_closed_at or now
