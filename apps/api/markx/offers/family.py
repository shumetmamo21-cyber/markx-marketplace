"""The choices of one product belong together (D-209).

A shop's own product in several sizes or colours has an offer for each of them, because pieces are
held, sold and given back by offer. For the shop it is one product all the same: one line in its
lists, one press to confirm its prices, one pause. This module says which offers belong together and
which of them stands for all.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import and_, case, exists, or_, select, tuple_
from sqlalchemy.orm import Session, aliased

from markx.catalog import choices
from markx.catalog.models import Product, ProductVariant
from markx.offers.models import Inventory, Offer, OfferStatus

# On `Offer` and `ProductVariant`: what counts as one product of a shop. To be counted with `distinct`.
LINE: Any = case((ProductVariant.choice.is_not(None), ProductVariant.product_id), else_=Offer.id)


def _turn(offer: Any, variant: Any) -> Any:
    """Which offer of a product comes first: one that the shop has not taken out, then a choice
    before the version from before there were any, then the order that the shop gave them."""
    return tuple_(
        offer.status == OfferStatus.REMOVED,
        variant.choice.is_(None),
        variant.position,
        variant.id,
    )


def stands_for_all() -> Any:
    """On the same three: the one offer of a product by which it stands in the shop's lists."""
    other, version = aliased(Offer), aliased(ProductVariant)
    return or_(
        Product.choices.is_(None),
        ~exists()
        .where(
            version.product_id == Product.id,
            other.variant_id == version.id,
            other.seller_id == Offer.seller_id,
            _turn(other, version) < _turn(Offer, ProductVariant),
        )
        .correlate(Offer, ProductVariant, Product),
    )


@dataclass(frozen=True, slots=True)
class Choice:
    """One size or colour that the shop sells."""

    offer: Offer
    inventory: Inventory
    variant: ProductVariant

    @property
    def available(self) -> int:
        return max(self.inventory.on_hand - self.inventory.reserved, 0)


def of_products(db: Session, products: Iterable[Product]) -> dict[uuid.UUID, list[Choice]]:
    """What each of these products comes in now, in the shop's own order; none for a product that
    has one version."""
    several = [product.id for product in products if product.choices is not None]
    found: dict[uuid.UUID, list[Choice]] = {one: [] for one in several}
    if several:
        for offer, inventory, variant in db.execute(
            select(Offer, Inventory, ProductVariant)
            .join(Inventory, Inventory.offer_id == Offer.id)
            .join(ProductVariant, ProductVariant.id == Offer.variant_id)
            .where(
                ProductVariant.product_id.in_(several),
                ProductVariant.choice.is_not(None),
                Offer.status != OfferStatus.REMOVED,
            )
            .order_by(ProductVariant.position, ProductVariant.id)
        ):
            found[variant.product_id].append(Choice(offer, inventory, variant))
    return found


def ids(db: Session, offer_ids: Sequence[uuid.UUID], *, taken_out_too: bool = False) -> list[uuid.UUID]:  # fmt: skip
    """These offers, and with each that is a choice all the others of its product, in the order in
    which offers are locked. What the shop has taken out is among them only when it was named, or
    with `taken_out_too`."""
    named, its = aliased(Offer), aliased(ProductVariant)
    together = and_(
        its.id == named.variant_id,
        its.product_id == ProductVariant.product_id,
        named.seller_id == Offer.seller_id,
    )
    several = select(Product.id).where(
        Product.id == ProductVariant.product_id, Product.choices.is_not(None)
    )
    with_it: Any = exists().where(named.id.in_(offer_ids), together, several.exists())
    if not taken_out_too:
        with_it = and_(with_it, Offer.status != OfferStatus.REMOVED)
    return list(
        db.scalars(
            select(Offer.id)
            .join(ProductVariant, ProductVariant.id == Offer.variant_id)
            .where(or_(Offer.id.in_(offer_ids), with_it))
            .order_by(Offer.id)
        )
    )


def locked(db: Session, offer_id: uuid.UUID, *, seller_id: uuid.UUID | None = None, taken_out_too: bool = False) -> list[Offer]:  # fmt: skip
    """The offer with this number first and then those that belong to it, all of them locked in the
    order in which everybody locks offers. Empty: there is no such offer (of this shop)."""
    wanted = [Offer.id == offer_id, *([Offer.seller_id == seller_id] if seller_id else [])]
    if db.scalar(select(Offer.id).where(*wanted)) is None:
        return []
    # Asked again once they are held: a size that came or went meanwhile is not missed.
    while True:
        found = ids(db, [offer_id], taken_out_too=taken_out_too)
        offers = {
            one.id: one
            for one in db.scalars(
                select(Offer)
                .where(Offer.id.in_(found))
                .order_by(Offer.id)
                .with_for_update(key_share=True)
                .execution_options(populate_existing=True)
            )
        }
        if ids(db, [offer_id], taken_out_too=taken_out_too) == found:
            return [offers.pop(offer_id), *offers.values()]


def on_sale(db: Session, product_ids: Sequence[uuid.UUID]) -> set[uuid.UUID]:
    """Those of these products of which some size or colour is on sale, there or not at this moment."""
    if not product_ids:
        return set()
    return set(
        db.scalars(
            select(ProductVariant.product_id)
            .join(Offer, Offer.variant_id == ProductVariant.id)
            .where(
                ProductVariant.product_id.in_(product_ids),
                ProductVariant.choice.is_not(None),
                ProductVariant.is_active,
                Offer.status == OfferStatus.ACTIVE,
            )
        )
    )


def choices_of(db: Session, offer_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, dict[str, Any]]:
    """What each of these offers is, to be kept with something else: in no language yet."""
    return {
        offer_id: {"ways": differs or [], "words": words or []}
        for offer_id, differs, words in db.execute(
            select(Offer.id, Product.choices, ProductVariant.choice)
            .join(ProductVariant, ProductVariant.id == Offer.variant_id)
            .join(Product, Product.id == ProductVariant.product_id)
            .where(Offer.id.in_(list(offer_ids)))
        )
    }


def called(kept: dict[str, Any] | None, language: str) -> str:
    return choices.label(kept["ways"], kept["words"], language) if kept else ""


def labels(db: Session, offer_ids: Iterable[uuid.UUID], language: str) -> dict[uuid.UUID, str]:
    """What the size or colour of each of these offers is called (D-209)."""
    found = list(offer_ids)
    if not found:
        return {}
    return {
        offer_id: choices.label(differs, choice or [], language)
        for offer_id, differs, choice in db.execute(
            select(Offer.id, Product.choices, ProductVariant.choice)
            .join(ProductVariant, ProductVariant.id == Offer.variant_id)
            .join(Product, Product.id == ProductVariant.product_id)
            .where(Offer.id.in_(found))
        )
    }
