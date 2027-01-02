"""Read queries for the catalogue. Nothing here changes data."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from math import ceil
from typing import Any

from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session

from markx.catalog import choices, service, visibility
from markx.catalog.models import (
    Attribute,
    AttributeOption,
    AttributeOptionTranslation,
    AttributeTranslation,
    AttributeType,
    Brand,
    Category,
    CategoryTranslation,
    ImageKind,
    ImageStatus,
    Product,
    ProductAlias,
    ProductImage,
    ProductStatus,
    ProductTranslation,
    ProductVariant,
)
from markx.core.errors import NotFound
from markx.saying_no import hidden
from markx.search.models import SearchDocument
from markx.sellers.models import Seller, SellerStatus, Store

OTHER_LANGUAGE = {"am": "en", "en": "am"}
MAX_MERGE_HOPS = 10


def _pick(texts: dict[str, str], language: str) -> str:
    """The text in the asked language, falling back to the other one."""
    return texts.get(language) or texts.get(OTHER_LANGUAGE[language]) or ""


def _category_names(db: Session, category_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, str]]:
    names: dict[uuid.UUID, dict[str, str]] = {}
    if not category_ids:
        return names
    for row in db.scalars(
        select(CategoryTranslation).where(CategoryTranslation.category_id.in_(category_ids))
    ):
        names.setdefault(row.category_id, {})[row.language] = row.name
    return names


def _with_goods(db: Session) -> set[str]:
    """The paths of the categories in which something can be ordered now, with those above."""
    paths = db.scalars(
        select(SearchDocument.category_path)
        .join(Product, Product.id == SearchDocument.product_id)
        .where(SearchDocument.in_stock, visibility.shown_to_buyers())
        .distinct()
    )
    out: set[str] = set()
    for path in paths:
        parts = path.split("/")
        out.update("/".join(parts[: count + 1]) for count in range(len(parts)))
    return out


def category_tree(
    db: Session, language: str, *, active_only: bool = True, goods_first: bool = False
) -> list[dict[str, Any]]:
    """`goods_first`: those with something to order before those with nothing (D-169), each
    in its own order."""
    query = select(Category).order_by(Category.position, Category.slug)
    if active_only:
        query = query.where(Category.is_active)
    categories = list(db.scalars(query))
    names = _category_names(db, [c.id for c in categories])
    nodes: dict[uuid.UUID, dict[str, Any]] = {
        c.id: {
            "id": c.id,
            "slug": c.slug,
            "path": c.path,
            "name": _pick(names.get(c.id, {}), language),
            "position": c.position,
            "is_active": c.is_active,
            "children": [],
        }
        for c in categories
    }
    roots: list[dict[str, Any]] = []
    for category in categories:
        parent = nodes.get(category.parent_id) if category.parent_id else None
        if parent is not None:
            parent["children"].append(nodes[category.id])
        elif category.parent_id is None:
            roots.append(nodes[category.id])
        # A child of a hidden parent is hidden with it.
    if goods_first:
        full = _with_goods(db)
        for several in (roots, *(node["children"] for node in nodes.values())):
            several.sort(key=lambda node: node["path"] not in full)
    return roots


def attributes_out(
    db: Session, rules: dict[str, service.AttributeRule], language: str
) -> list[dict[str, Any]]:
    attribute_ids = [rule.attribute.id for rule in rules.values()]
    if not attribute_ids:
        return []
    names: dict[uuid.UUID, dict[str, str]] = {}
    for name_row in db.scalars(
        select(AttributeTranslation).where(AttributeTranslation.attribute_id.in_(attribute_ids))
    ):
        names.setdefault(name_row.attribute_id, {})[name_row.language] = name_row.name
    options: dict[uuid.UUID, list[AttributeOption]] = {}
    for option in db.scalars(
        select(AttributeOption)
        .where(AttributeOption.attribute_id.in_(attribute_ids))
        .order_by(AttributeOption.position, AttributeOption.code)
    ):
        options.setdefault(option.attribute_id, []).append(option)
    labels: dict[uuid.UUID, dict[str, str]] = {}
    option_ids = [o.id for group in options.values() for o in group]
    if option_ids:
        for label_row in db.scalars(
            select(AttributeOptionTranslation).where(
                AttributeOptionTranslation.option_id.in_(option_ids)
            )
        ):
            labels.setdefault(label_row.option_id, {})[label_row.language] = label_row.label
    return [
        {
            "id": rule.attribute.id,
            "code": code,
            "data_type": rule.attribute.data_type,
            "unit": rule.attribute.unit,
            "name": _pick(names.get(rule.attribute.id, {}), language),
            "is_required": rule.is_required,
            "is_filterable": rule.is_filterable,
            "is_variant_defining": rule.is_variant_defining,
            "options": [
                {"code": o.code, "label": _pick(labels.get(o.id, {}), language)}
                for o in options.get(rule.attribute.id, [])
            ],
        }
        for code, rule in sorted(rules.items(), key=lambda item: (item[1].position, item[0]))
    ]


def category_detail(db: Session, slug: str, language: str) -> dict[str, Any]:
    category = db.scalar(select(Category).where(Category.slug == slug, Category.is_active))
    if category is None:
        raise NotFound("category_not_found", "That category was not found.")
    parts = category.path.split("/")
    ancestors = list(
        db.scalars(
            select(Category)
            .where(Category.path.in_(["/".join(parts[: i + 1]) for i in range(len(parts))]))
            .order_by(Category.path)
        )
    )
    children = list(
        db.scalars(
            select(Category)
            .where(Category.parent_id == category.id, Category.is_active)
            .order_by(Category.position, Category.slug)
        )
    )
    names = _category_names(db, [c.id for c in ancestors + children])
    rules = service.attribute_rules(db, category)
    full = _with_goods(db) if children else set()

    def brief(c: Category) -> dict[str, Any]:
        return {
            "id": c.id,
            "slug": c.slug,
            "path": c.path,
            "name": _pick(names.get(c.id, {}), language),
        }

    return {
        **brief(category),
        "breadcrumbs": [brief(c) for c in sorted(ancestors, key=lambda c: c.path.count("/"))],
        "children": [brief(c) for c in sorted(children, key=lambda c: c.path not in full)],
        "attributes": attributes_out(db, rules, language),
    }


def list_brands(db: Session) -> list[Brand]:
    return list(db.scalars(select(Brand).order_by(Brand.name)))


def all_attributes(db: Session, language: str) -> list[dict[str, Any]]:
    """Every attribute, for the staff console."""
    rules = {
        a.code: service.AttributeRule(
            attribute=a, is_required=False, is_filterable=False, is_variant_defining=False,
            position=0, option_codes=frozenset(),
        )
        for a in db.scalars(select(Attribute).order_by(Attribute.code))
    }  # fmt: skip
    return attributes_out(db, rules, language)


def resolve_merged(db: Session, product: Product) -> Product:
    """Follow a merged product to its survivor."""
    hops = 0
    while product.status == ProductStatus.MERGED and product.merged_into_id is not None:
        survivor = db.get(Product, product.merged_into_id)
        if survivor is None or hops >= MAX_MERGE_HOPS:
            break
        product, hops = survivor, hops + 1
    return product


def _format_number(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _display(attributes: dict[str, dict[str, Any]], code: str, value: Any) -> str:
    """One detail of a product in words, by the attributes of its category (`attributes_out`)."""
    attribute = attributes.get(code)
    if attribute is None:
        return str(value)
    if attribute["data_type"] == AttributeType.OPTION:
        return next((o["label"] for o in attribute["options"] if o["code"] == value), str(value))
    if attribute["data_type"] == AttributeType.NUMBER:
        unit = f" {attribute['unit']}" if attribute["unit"] else ""
        return f"{_format_number(value)}{unit}"
    return str(value)


def _variant_label(attributes: dict[str, dict[str, Any]], values: dict[str, Any]) -> str:
    return " · ".join(_display(attributes, code, values[code]) for code in sorted(values))


def product_out(
    db: Session, product: Product, language: str, *, for_staff: bool = False
) -> dict[str, Any]:
    texts: dict[str, ProductTranslation] = {
        t.language: t
        for t in db.scalars(
            select(ProductTranslation).where(ProductTranslation.product_id == product.id)
        )
    }
    names = {lang: t.name for lang, t in texts.items()}
    descriptions = {lang: t.description for lang, t in texts.items()}

    category = db.get(Category, product.category_id)
    assert category is not None
    category_name = _pick(_category_names(db, [category.id]).get(category.id, {}), language)
    brand = db.get(Brand, product.brand_id) if product.brand_id else None

    rules = service.attribute_rules(db, category)
    attributes = {a["code"]: a for a in attributes_out(db, rules, language)}

    variants = list(
        db.scalars(
            select(ProductVariant)
            .where(ProductVariant.product_id == product.id)
            .order_by(ProductVariant.position, ProductVariant.id)
        )
    )
    out: dict[str, Any] = {
        "id": product.id,
        "slug": product.slug,
        "status": product.status,
        "name": _pick(names, language),
        "description": _pick(descriptions, language),
        "name_am": names.get("am", ""),
        "name_en": names.get("en", ""),
        "model": product.model,
        "category": {
            "id": category.id,
            "slug": category.slug,
            "path": category.path,
            "name": category_name,
        },
        "brand": {"id": brand.id, "slug": brand.slug, "name": brand.name} if brand else None,
        "specs": [
            {
                "code": code,
                "name": attributes[code]["name"] if code in attributes else code,
                "value": value,
                "display": _display(attributes, code, value),
            }
            for code, value in sorted(product.specs.items())
        ],
        "variants": [
            {
                "id": v.id,
                "attribute_values": v.attribute_values,
                "label": choices.label(product.choices, v.choice, language)
                if v.choice is not None
                else _variant_label(attributes, v.attribute_values),
                "words": [
                    choices.word_of(way, word, language)
                    for way, word in zip(choices.read(product.choices), v.choice, strict=False)
                ]
                if v.choice is not None
                else None,
                "colour": choices.colour_of(product.choices, v.choice),
                "model_code": v.model_code,
                "is_active": v.is_active,
            }
            for v in variants
        ],
        # What a buyer chooses before ordering (D-209): "Size", "Colour"; empty: nothing.
        "differs_in": [choices.name_of(way, language) for way in choices.read(product.choices)],
        "redirected_from": None,
        "handmade": product.handmade,
        "sold_by": None,
        "unit": product.unit,
    }
    if product.owner_seller_id is not None:
        store = db.scalar(select(Store).where(Store.seller_id == product.owner_seller_id))
        if store is not None:
            out["sold_by"] = {"store_slug": store.slug, "store_name": store.name}
    if for_staff:
        ready = _ready_photo_counts(db, [product.id]).get(product.id, 0)
        out["photo_count"] = ready
        out["shown_to_buyers"] = visibility.is_shown(db, product)
        out["description_am"] = descriptions.get("am", "")
        out["description_en"] = descriptions.get("en", "")
        out["review_note"] = product.review_note
        out["merged_into_id"] = product.merged_into_id
        out["proposed_by_seller_id"] = product.proposed_by_seller_id
        out["owner_seller_id"] = product.owner_seller_id
        out["aliases"] = [
            {"id": a.id, "alias": a.alias, "script": a.script}
            for a in db.scalars(
                select(ProductAlias)
                .where(ProductAlias.product_id == product.id)
                .order_by(ProductAlias.alias)
            )
        ]
    return out


def variant_labels(db: Session, products: Iterable[Product], language: str) -> dict[uuid.UUID, str]:
    """Each variant's label ("Black · 128 GB"), exactly as the product page
    shows it, for screens that list variants of several products. Asked for all of them
    together, and what a category's details are called once for each category (D-170): most
    products have one version without a label."""
    category_of, differs = {}, {}
    for product in products:
        category_of[product.id], differs[product.id] = product.category_id, product.choices
    labels: dict[uuid.UUID, str] = {}
    attributes: dict[uuid.UUID, dict[str, dict[str, Any]]] = {}
    for variant in db.scalars(
        select(ProductVariant).where(ProductVariant.product_id.in_(category_of))
    ):
        category_id = category_of[variant.product_id]
        if variant.attribute_values and category_id not in attributes:
            category = db.get(Category, category_id)
            assert category is not None
            rules = service.attribute_rules(db, category)
            attributes[category_id] = {a["code"]: a for a in attributes_out(db, rules, language)}
        labels[variant.id] = (
            choices.label(differs[variant.product_id], variant.choice, language)
            if variant.choice is not None
            else _variant_label(attributes.get(category_id, {}), variant.attribute_values)
        )
    return labels


def public_product(db: Session, slug: str, language: str) -> dict[str, Any]:
    """An approved product with a ready photo (D-113) by its link name. A
    merged product forwards to its survivor. Drafts, proposals, archived
    products and products without a photo are not found."""
    not_found = NotFound("product_not_found", "That product was not found.")
    product = db.scalar(select(Product).where(Product.slug == slug))
    if product is None:
        raise not_found
    survivor = resolve_merged(db, product)
    if not visibility.is_shown(db, survivor):
        raise not_found
    if survivor.owner_seller_id is not None and hidden.hides_shop(db, survivor.owner_seller_id):
        store = db.scalar(select(Store).where(Store.seller_id == survivor.owner_seller_id))
        raise hidden.shop_is_hidden(store)  # its own goods are gone with it (D-216)
    out = product_out(db, survivor, language)
    if survivor.id != product.id:
        out["redirected_from"] = slug
    return out


def staff_products(
    db: Session,
    language: str,
    *,
    status: str | None,
    limit: int,
    missing_photo: bool = False,
    shared_only: bool = False,
    oldest_first: bool = False,
    after: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    """The staff product list. `missing_photo` lists the products that are
    approved but hidden from buyers because no photo is ready (D-113). `shared_only`: the
    shared catalogue, without the shops' own listings. `after`: what follows that product
    in the order that was asked for (D-150)."""
    place = tuple_(Product.created_at, Product.id)
    query = select(Product).limit(limit)
    query = query.order_by(*((c if oldest_first else c.desc()) for c in place.clauses))
    if after is not None:
        there = select(Product.created_at, Product.id).where(Product.id == after).scalar_subquery()
        query = query.where(place > there if oldest_first else place < there)
    if shared_only:
        query = query.where(Product.owner_seller_id.is_(None))
    if status is not None:
        query = query.where(Product.status == status)
    if missing_photo:
        query = query.where(
            Product.status == ProductStatus.APPROVED.value,
            ~visibility.has_ready_photo(Product.id),
            # Not one that staff took down: its photos are out for that reason (D-137).
            visibility.listing_may_show(),
        )
    products = list(db.scalars(query))
    names: dict[uuid.UUID, dict[str, str]] = {}
    told: dict[uuid.UUID, dict[str, str]] = {}
    sorts: dict[uuid.UUID, dict[str, str]] = {}
    photos: dict[uuid.UUID, int] = {}
    if products:
        ids = [p.id for p in products]
        sorts = _category_names(db, list({p.category_id for p in products}))
        for t in db.scalars(
            select(ProductTranslation).where(ProductTranslation.product_id.in_(ids))
        ):
            names.setdefault(t.product_id, {})[t.language] = t.name
            if t.description:
                told.setdefault(t.product_id, {})[t.language] = t.description
        photos = _ready_photo_counts(db, ids)
    shown = visibility.shown_ids(db, {p.id for p in products})
    return [
        {
            "id": p.id,
            "slug": p.slug,
            "status": p.status,
            "name": _pick(names.get(p.id, {}), language),
            "category": _pick(sorts.get(p.category_id, {}), language),
            # Its beginning: the whole of it stands on the product's own page.
            "description": " ".join(_pick(told.get(p.id, {}), language).split())[:200],
            "proposed_by_seller_id": p.proposed_by_seller_id,
            "owner_seller_id": p.owner_seller_id,
            "created_at": p.created_at,
            "photo_count": photos.get(p.id, 0),
            "shown_to_buyers": p.id in shown,
        }
        for p in products
    ]


def _ready_photo_counts(db: Session, product_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    """Ready catalogue pictures per product: what a buyer would see (D-113)."""
    rows = db.execute(
        select(ProductImage.product_id, func.count())
        .where(
            ProductImage.product_id.in_(product_ids),
            ProductImage.kind == ImageKind.CATALOGUE.value,
            ProductImage.status == ImageStatus.READY.value,
        )
        .group_by(ProductImage.product_id)
    )
    return {product_id: int(count) for product_id, count in rows}


# -- every public page (D-141) -----------------------------------------------------------

# A file for search engines may name 50,000 addresses, and each of these has two.
PAGES_IN_A_FILE = 16_000


def public_pages(db: Session, file: int = 1) -> dict[str, Any]:
    """The short names of everything that has a page of its own which everybody may
    open: products that buyers see, shops that trade, categories in use. In as many files
    as they need (D-193): the categories, then the shops, then the products, the newest first."""
    skip = (file - 1) * PAGES_IN_A_FILE
    trading = select(Store.slug).join(Seller).where(Seller.status == SellerStatus.ACTIVE)
    stores = list(db.scalars(trading.order_by(Store.slug).limit(PAGES_IN_A_FILE).offset(skip)))
    all_stores = db.scalar(select(func.count()).select_from(trading.subquery())) or 0
    shown = select(Product.slug).where(visibility.on_a_card())
    all_products = db.scalar(select(func.count()).select_from(shown.subquery())) or 0
    room = PAGES_IN_A_FILE - len(stores)
    products = list(
        db.scalars(
            shown.order_by(Product.created_at.desc(), Product.id.desc())
            .limit(room)
            .offset(max(0, skip - all_stores))
        )
    )
    categories = (
        db.scalars(select(Category.slug).where(Category.is_active).order_by(Category.slug)).all()
        if file == 1
        else []
    )
    return {
        "products": products,
        "stores": stores,
        "categories": list(categories),
        "files": max(1, ceil((all_stores + all_products) / PAGES_IN_A_FILE)),
    }
