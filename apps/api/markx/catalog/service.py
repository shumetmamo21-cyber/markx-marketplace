"""The shared catalogue (blueprint D.5, D.6, G.2).

Staff own the product pages. One clean page per product is what makes offers
comparable and keeps search free of duplicates. Products are archived or
merged, never deleted.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from markx.accounts.permissions import SELLER_PERMISSIONS, SellerCapability
from markx.amharic import service as amharic
from markx.audit.service import Actor, record_by
from markx.catalog import visibility
from markx.catalog.models import (
    Attribute,
    AttributeOption,
    AttributeOptionTranslation,
    AttributeTranslation,
    AttributeType,
    Brand,
    Category,
    CategoryAttribute,
    CategoryTranslation,
    Product,
    ProductAlias,
    ProductStatus,
    ProductTranslation,
    ProductVariant,
    RestrictedTerm,
)
from markx.core.errors import Conflict, NotFound, ValidationFailed
from markx.core.ethiopic import detect_script, mark_unseen, normalize_text, unseen_pattern
from markx.core.slugs import FEWEST_LETTERS, made_slug, slug_by_sound, slugify
from markx.images import copies
from markx.notifications import service as notifications
from markx.offers.models import Offer
from markx.search import service as search
from markx.sellers.models import SellerMember
from markx.trust import conflict

MAX_CATEGORY_DEPTH = 3
MAX_VARIANTS_PER_PRODUCT = 60


# ------------------------------------------------------------------ categories


def get_category(db: Session, category_id: uuid.UUID) -> Category:
    category = db.get(Category, category_id)
    if category is None:
        raise NotFound("category_not_found", "That category was not found.")
    return category


def _set_category_names(db: Session, category_id: uuid.UUID, names: Mapping[str, str]) -> None:
    for language, name in names.items():
        db.execute(
            pg_insert(CategoryTranslation)
            .values(category_id=category_id, language=language, name=name)
            .on_conflict_do_update(
                index_elements=[CategoryTranslation.category_id, CategoryTranslation.language],
                set_={"name": name},
            )
        )


def create_category(
    db: Session,
    actor: Actor,
    *,
    slug: str,
    name_am: str,
    name_en: str,
    parent_id: uuid.UUID | None = None,
    position: int = 0,
    default_commission_bps: int = 0,
) -> Category:
    path = slug
    if parent_id is not None:
        parent = get_category(db, parent_id)
        if parent.path.count("/") + 2 > MAX_CATEGORY_DEPTH:
            raise ValidationFailed(
                "category_too_deep", f"Categories nest at most {MAX_CATEGORY_DEPTH} levels."
            )
        path = f"{parent.path}/{slug}"
    category = Category(
        parent_id=parent_id,
        slug=slug,
        path=path,
        position=position,
        default_commission_bps=default_commission_bps,
    )
    db.add(category)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise Conflict("category_slug_taken", "A category with that link name exists.") from exc
    # Every customer-facing text exists in Amharic and English (D.23 rule 8).
    _set_category_names(db, category.id, {"am": name_am, "en": name_en})
    record_by(
        db, actor, "category.create", "category", category.id,
        after={"path": path, "name_en": name_en, "default_commission_bps": default_commission_bps},
    )  # fmt: skip
    return category


def update_category(
    db: Session,
    actor: Actor,
    category_id: uuid.UUID,
    *,
    name_am: str | None = None,
    name_en: str | None = None,
    position: int | None = None,
    is_active: bool | None = None,
) -> Category:
    category = get_category(db, category_id)
    before = {"position": category.position, "is_active": category.is_active}
    names = {k: v for k, v in (("am", name_am), ("en", name_en)) if v is not None}
    if names:
        _set_category_names(db, category.id, names)
        from markx.search.service import read_soon_in_category

        read_soon_in_category(db, category.path)
    if position is not None:
        category.position = position
    if is_active is not None:
        category.is_active = is_active
    db.flush()
    record_by(
        db, actor, "category.update", "category", category.id, before=before,
        after={"position": category.position, "is_active": category.is_active, **names},
    )  # fmt: skip
    return category


def category_and_ancestor_ids(db: Session, category: Category) -> list[uuid.UUID]:
    """A category inherits the attributes of every category above it."""
    parts = category.path.split("/")
    paths = ["/".join(parts[: i + 1]) for i in range(len(parts))]
    return list(db.scalars(select(Category.id).where(Category.path.in_(paths))))


# ------------------------------------------------------------------ attributes


@dataclass(frozen=True, slots=True)
class OptionInput:
    code: str
    label_am: str
    label_en: str


def create_attribute(
    db: Session,
    actor: Actor,
    *,
    code: str,
    data_type: AttributeType,
    name_am: str,
    name_en: str,
    unit: str | None = None,
    options: Sequence[OptionInput] = (),
) -> Attribute:
    if data_type == AttributeType.OPTION and not options:
        raise ValidationFailed("options_required", "A list attribute needs at least one option.")
    if data_type != AttributeType.OPTION and options:
        raise ValidationFailed("options_not_allowed", "Only a list attribute has options.")
    attribute = Attribute(code=code, data_type=data_type.value, unit=unit)
    db.add(attribute)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise Conflict("attribute_code_taken", "An attribute with that code exists.") from exc
    db.add_all(
        [
            AttributeTranslation(attribute_id=attribute.id, language="am", name=name_am),
            AttributeTranslation(attribute_id=attribute.id, language="en", name=name_en),
        ]
    )
    for position, option in enumerate(options):
        add_attribute_option(db, attribute, option, position=position)
    db.flush()
    record_by(
        db, actor, "attribute.create", "attribute", attribute.id,
        after={"code": code, "data_type": data_type.value, "options": [o.code for o in options]},
    )  # fmt: skip
    return attribute


def add_attribute_option(
    db: Session, attribute: Attribute, option: OptionInput, *, position: int = 0
) -> AttributeOption:
    if attribute.data_type != AttributeType.OPTION:
        raise ValidationFailed("options_not_allowed", "Only a list attribute has options.")
    row = AttributeOption(attribute_id=attribute.id, code=option.code, position=position)
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise Conflict("option_code_taken", "That option already exists.") from exc
    db.add_all(
        [
            AttributeOptionTranslation(option_id=row.id, language="am", label=option.label_am),
            AttributeOptionTranslation(option_id=row.id, language="en", label=option.label_en),
        ]
    )
    return row


def correct_names(
    db: Session, actor: Actor, attribute_id: uuid.UUID, *, option: str | None = None,
    am: str | None = None, en: str | None = None,
) -> None:  # fmt: skip
    """Another name for a detail, or for one of its choices (`option`, its code), in one
    language or in both (D-160). What a product has is kept by the code, so every product,
    filter and cart reads the new name at once; an order keeps the words it was placed with.
    A correction of the Amharic that the founder took and that stands here now is finished."""
    # Whoever corrects names of the same detail waits here for the one before.
    attribute = db.scalar(
        select(Attribute).where(Attribute.id == attribute_id).with_for_update(key_share=True)
    )
    if attribute is None:
        raise NotFound("attribute_not_found", "That attribute was not found.")
    model: type[AttributeTranslation | AttributeOptionTranslation]
    if option is None:
        model, key, word = AttributeTranslation, {"attribute_id": attribute.id}, "name"
    else:
        choice = db.scalar(
            select(AttributeOption.id).where(
                AttributeOption.attribute_id == attribute.id, AttributeOption.code == option
            )
        )
        if choice is None:
            raise NotFound("option_not_found", "That choice was not found.")
        model, key, word = AttributeOptionTranslation, {"option_id": choice}, "label"
    before: dict[str, str | None] = {}
    after: dict[str, str] = {}
    for language, name in (("am", am), ("en", en)):
        if name is None:
            continue
        row = db.get(model, {**key, "language": language}, populate_existing=True)
        was = getattr(row, word) if row is not None else None
        if was == name:
            continue
        if row is None:
            db.add(model(**key, language=language, **{word: name}))
        else:
            setattr(row, word, name)
        before[language], after[language] = was, name
    if not after:
        return  # sent once more, or nothing was changed
    db.flush()
    if option is not None:
        # The words of a choice are words of every product that has it (D-193).
        from markx.search.models import SearchDocument
        from markx.search.service import read_soon

        read_soon(db, SearchDocument.facets.has_key(attribute.code))
    record_by(
        db, actor, "attribute.names_corrected", "attribute", attribute.id, before=before,
        after={"code": attribute.code, **({"option": option} if option else {}), **after},
    )  # fmt: skip
    amharic.note_live(db, datetime.now(UTC))


def attach_attribute(
    db: Session,
    actor: Actor,
    category_id: uuid.UUID,
    attribute_id: uuid.UUID,
    *,
    is_required: bool = False,
    is_filterable: bool = False,
    is_variant_defining: bool = False,
    position: int = 0,
) -> CategoryAttribute:
    category = get_category(db, category_id)
    attribute = db.get(Attribute, attribute_id)
    if attribute is None:
        raise NotFound("attribute_not_found", "That attribute was not found.")
    # A variant is one choice from a fixed list, so only list attributes define variants.
    if is_variant_defining and attribute.data_type != AttributeType.OPTION:
        raise ValidationFailed(
            "variant_attribute_must_be_a_list", "Only a list attribute can define variants."
        )
    link = db.get(CategoryAttribute, (category.id, attribute.id))
    if link is None:
        link = CategoryAttribute(category_id=category.id, attribute_id=attribute.id)
        db.add(link)
    link.is_required = is_required
    link.is_filterable = is_filterable
    link.is_variant_defining = is_variant_defining
    link.position = position
    db.flush()
    record_by(
        db, actor, "category_attribute.set", "category", category.id,
        after={
            "attribute": attribute.code, "is_required": is_required,
            "is_filterable": is_filterable, "is_variant_defining": is_variant_defining,
        },
    )  # fmt: skip
    return link


@dataclass(frozen=True, slots=True)
class AttributeRule:
    attribute: Attribute
    is_required: bool
    is_filterable: bool
    is_variant_defining: bool
    position: int
    option_codes: frozenset[str]


def attribute_rules(db: Session, category: Category) -> dict[str, AttributeRule]:
    """The attribute rules a product in this category must satisfy, by code.

    Rules set on the category itself win over rules inherited from above.
    """
    ids = category_and_ancestor_ids(db, category)
    path_length = {
        cid: path.count("/")
        for cid, path in db.execute(select(Category.id, Category.path).where(Category.id.in_(ids)))
    }
    rows = db.execute(
        select(CategoryAttribute, Attribute)
        .join(Attribute, Attribute.id == CategoryAttribute.attribute_id)
        .where(CategoryAttribute.category_id.in_(ids))
    ).all()
    options: dict[uuid.UUID, set[str]] = {}
    attribute_ids = [attribute.id for _, attribute in rows]
    if attribute_ids:
        for attribute_id, code in db.execute(
            select(AttributeOption.attribute_id, AttributeOption.code).where(
                AttributeOption.attribute_id.in_(attribute_ids)
            )
        ):
            options.setdefault(attribute_id, set()).add(code)
    rules: dict[str, AttributeRule] = {}
    # Shallowest first, so a deeper category's rule overwrites an inherited one.
    for link, attribute in sorted(rows, key=lambda r: path_length[r[0].category_id]):
        rules[attribute.code] = AttributeRule(
            attribute=attribute,
            is_required=link.is_required,
            is_filterable=link.is_filterable,
            is_variant_defining=link.is_variant_defining,
            position=link.position,
            option_codes=frozenset(options.get(attribute.id, ())),
        )
    return rules


# ---------------------------------------------------------------------- brands


def create_brand(db: Session, actor: Actor, *, name: str, slug: str | None = None) -> Brand:
    brand = Brand(name=name, slug=slug or slugify(name))
    if not brand.slug:
        raise ValidationFailed("slug_required", "Give this brand a link name in Latin letters.")
    db.add(brand)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise Conflict("brand_exists", "That brand already exists.") from exc
    record_by(
        db, actor, "brand.create", "brand", brand.id, after={"name": name, "slug": brand.slug}
    )
    return brand


# ------------------------------------------------------------ restricted goods


def add_restricted_term(
    db: Session, actor: Actor, *, term: str, reason: str = ""
) -> RestrictedTerm:
    normalized = normalize_text(term)
    if not normalized:
        raise ValidationFailed("term_empty", "Enter a word or phrase.")
    row = RestrictedTerm(term=term.strip(), normalized=normalized, reason=reason.strip())
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise Conflict("term_exists", "That term is already on the list.") from exc
    record_by(db, actor, "restricted_term.add", "restricted_term", row.id, after={"term": row.term})
    return row


def remove_restricted_term(db: Session, actor: Actor, term_id: uuid.UUID) -> None:
    row = db.get(RestrictedTerm, term_id)
    if row is None:
        raise NotFound("term_not_found", "That term was not found.")
    record_by(
        db, actor, "restricted_term.remove", "restricted_term", row.id, before={"term": row.term}
    )
    db.delete(row)


def refuse_restricted(db: Session, texts: Mapping[str, Mapping[str, str]]) -> None:
    """Nothing of the list of goods that are never sold. `texts`: each under the name of its field and
    its language, so that the page can say where the word stands (D-211)."""
    for name, its in texts.items():
        found = find_restricted_term(db, *its.values())
        if found is not None:
            # In both, because the shop wrote one of them alone: the page knows which.
            where = [lang for lang, text in its.items() if find_restricted_term(db, text)]
            field = f"{name}_{where[0]}" if len(where) == 1 and len(its) > 1 else name
            raise ValidationFailed(
                "restricted_goods",
                "This item is on the restricted-goods list and cannot be listed.",
                details={"term": found.term, "field": field},
            )


def find_restricted_term(db: Session, *texts: str) -> RestrictedTerm | None:
    """The first restricted term that appears, as whole words, in any of the texts.

    Texts are normalised the same way search is, so ሠ/ሰ spellings and letter
    case cannot be used to slip past the list. Letters that nobody can see count
    as nothing inside a word, and as a space between two (D-137).
    """
    terms = list(db.scalars(select(RestrictedTerm)))
    if not terms:
        return None
    haystacks = [f" {mark_unseen(text)} " for text in texts if text]
    for term in terms:
        needle = unseen_pattern(term.normalized)
        if any(needle.search(haystack) for haystack in haystacks):
            return term
    return None


# -------------------------------------------------------------------- products


@dataclass(frozen=True, slots=True)
class VariantInput:
    attribute_values: Mapping[str, str]
    model_code: str | None = None


def attribute_key(values: Mapping[str, str]) -> str:
    """The canonical text of a variant's attribute set: "colour=black|storage=128gb".

    Sorted by attribute code, so the same set always gives the same key and the
    database's unique constraint can reject a duplicate variant.
    """
    return "|".join(f"{code}={values[code]}" for code in sorted(values))


def _validate_specs(rules: Mapping[str, AttributeRule], specs: Mapping[str, Any]) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for code, value in specs.items():
        rule = rules.get(code)
        if rule is None:
            raise ValidationFailed(
                "attribute_not_in_category", f"This category has no attribute named {code}."
            )
        if rule.is_variant_defining:
            raise ValidationFailed(
                "attribute_belongs_to_variants",
                f"{code} is set on each variant, not on the product.",
            )
        kind = rule.attribute.data_type
        if kind == AttributeType.NUMBER:
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise ValidationFailed("attribute_value_invalid", f"{code} must be a number.")
        elif kind == AttributeType.OPTION:
            if not isinstance(value, str) or value not in rule.option_codes:
                raise ValidationFailed(
                    "attribute_value_invalid", f"{code} must be one of its options."
                )
        elif not isinstance(value, str) or not value.strip() or len(value) > 200:
            raise ValidationFailed("attribute_value_invalid", f"{code} must be a short text.")
        clean[code] = value.strip() if isinstance(value, str) else value
    for code, rule in rules.items():
        if rule.is_required and not rule.is_variant_defining and code not in clean:
            raise ValidationFailed("attribute_required", f"{code} is required in this category.")
    return clean


def _validate_variants(
    rules: Mapping[str, AttributeRule], variants: Sequence[VariantInput]
) -> list[VariantInput]:
    if not variants:
        # A product with nothing to choose still has one variant for offers to attach to.
        variants = [VariantInput(attribute_values={})]
    if len(variants) > MAX_VARIANTS_PER_PRODUCT:
        raise ValidationFailed("too_many_variants", "That is too many variants for one product.")
    variant_codes = {code for code, rule in rules.items() if rule.is_variant_defining}
    required = {code for code in variant_codes if rules[code].is_required}
    key_sets = {frozenset(v.attribute_values) for v in variants}
    if len(key_sets) > 1:
        raise ValidationFailed(
            "variants_inconsistent", "Every variant of a product must set the same attributes."
        )
    seen: set[str] = set()
    for variant in variants:
        for code, value in variant.attribute_values.items():
            if code not in variant_codes:
                raise ValidationFailed(
                    "attribute_not_variant_defining",
                    f"{code} does not define variants in this category.",
                )
            if value not in rules[code].option_codes:
                raise ValidationFailed(
                    "attribute_value_invalid", f"{code} must be one of its options."
                )
        missing = required - set(variant.attribute_values)
        if missing:
            raise ValidationFailed(
                "attribute_required", f"{sorted(missing)[0]} is required on every variant."
            )
        key = attribute_key(variant.attribute_values)
        if key in seen:
            raise Conflict("variant_duplicate", "Two variants have the same attributes.")
        seen.add(key)
    return list(variants)


def _unique_product_slug(db: Session, wanted: str) -> str:
    base = slugify(wanted)
    if not base:
        raise ValidationFailed("slug_required", "Give this product a link name in Latin letters.")
    taken = set(db.scalars(select(Product.slug).where(Product.slug.like(f"{base}%"))))
    if base not in taken:
        return base
    for n in range(2, 1000):
        candidate = f"{base[:74]}-{n}"
        if candidate not in taken:
            return candidate
    raise Conflict("slug_exhausted", "Choose a different link name.")


def _listing_slug(db: Session, name: str) -> str:
    """The address of a shop's own listing: from its name, or a short one that MarkX makes
    when the name has no Latin letters (D-147) or only one or two, which say nothing of the
    product: "ሸሚዝ XL" (D-150). Kept for ever: a new name changes no address."""
    if len(re.findall("[a-z]", slugify(name))) >= FEWEST_LETTERS:
        return _unique_product_slug(db, name)
    for _ in range(20):
        candidate = made_slug()
        if db.scalar(select(Product.id).where(Product.slug == candidate)) is None:
            return candidate
    raise Conflict("slug_exhausted", "Choose a different link name.")


def _proposed_slug(db: Session, name_am: str, name_en: str) -> str:
    """The address of a product that a shop suggests: from its English name; when it wrote only Amharic,
    from the sound of the name, as a shop's own link (D-192), and else a short one that MarkX makes
    (D-195)."""
    for name in (slugify(name_en), slug_by_sound(name_en), slug_by_sound(name_am)):
        if len(re.findall("[a-z]", name)) >= FEWEST_LETTERS:
            return _unique_product_slug(db, name)
    return _listing_slug(db, "")


def _tell_who_proposed(
    db: Session,
    product: Product,
    template: str,
    *,
    slug: str | None = None,
    note: str | None = None,
) -> None:
    """What MarkX decided about a suggestion, to those of the shop who may suggest products (D-195)."""
    if product.proposed_by_seller_id is None:
        return
    params: dict[str, Any] = {"seller_id": str(product.proposed_by_seller_id)}
    for language, name in db.execute(
        select(ProductTranslation.language, ProductTranslation.name).where(
            ProductTranslation.product_id == product.id
        )
    ).all():
        params[f"product_{language}"] = name
    if slug:
        params["product_slug"] = slug
    if note:
        params["note"] = note
    roles = [role.value for role in SELLER_PERMISSIONS[SellerCapability.PROPOSE_PRODUCTS]]
    for user_id in db.scalars(
        select(SellerMember.user_id)
        .where(
            SellerMember.seller_id == product.proposed_by_seller_id,
            SellerMember.is_active,
            SellerMember.role.in_(roles),
        )
        .order_by(SellerMember.created_at)
    ):
        notifications.notify(db, user_id, template, params)


def _set_product_text(
    db: Session, product_id: uuid.UUID, language: str, name: str, description: str
) -> None:
    db.execute(
        pg_insert(ProductTranslation)
        .values(product_id=product_id, language=language, name=name, description=description)
        .on_conflict_do_update(
            index_elements=[ProductTranslation.product_id, ProductTranslation.language],
            set_={"name": name, "description": description},
        )
    )
    search.queue_rebuild(db, [product_id])  # a Core statement: the flush listener cannot see it


def get_product(db: Session, product_id: uuid.UUID) -> Product:
    product = db.get(Product, product_id)
    if product is None:
        raise NotFound("product_not_found", "That product was not found.")
    return product


def proposal_sent_before(db: Session, seller_id: uuid.UUID, key: str) -> Product | None:
    """The suggestion this shop has already sent with this key: its answer was
    lost with the connection, and the page sends it again (D-128). Two at the
    same moment wait for each other here, so the second finds the first."""
    db.execute(
        select(
            func.pg_advisory_xact_lock(
                func.hashtextextended(f"product-proposal:{seller_id}:{key}", 0)
            )
        )
    )
    return db.scalar(
        select(Product).where(
            Product.proposed_by_seller_id == seller_id, Product.proposal_key == key
        )
    )


def listing_sent_before(db: Session, seller_id: uuid.UUID, key: str) -> Product | None:
    """The shop's own product that was already made from the form with this key (D-147), as
    `proposal_sent_before`: two at the same moment wait for each other here."""
    db.execute(
        select(
            func.pg_advisory_xact_lock(func.hashtextextended(f"own-listing:{seller_id}:{key}", 0))
        )
    )
    return db.scalar(
        select(Product).where(Product.owner_seller_id == seller_id, Product.listing_key == key)
    )


def create_product(
    db: Session,
    actor: Actor,
    *,
    category_id: uuid.UUID,
    name_am: str,
    name_en: str,
    description_am: str = "",
    description_en: str = "",
    brand_id: uuid.UUID | None = None,
    model: str | None = None,
    slug: str | None = None,
    specs: Mapping[str, Any] | None = None,
    variants: Sequence[VariantInput] = (),
    status: ProductStatus = ProductStatus.DRAFT,
    proposed_by_seller_id: uuid.UUID | None = None,
    owner_seller_id: uuid.UUID | None = None,
    handmade: bool = False,
    proposal_key: str | None = None,
    listing_key: str | None = None,
) -> Product:
    """Create a shared-catalogue product with its variants, or a shop's own
    listing (`owner_seller_id`, D-114).

    Staff create products as drafts; a seller's proposal arrives as
    pending_review and is shown to nobody until staff approve it. A product
    is approved only once it has a photo (D-113), and a new product has none
    yet, so asking for `approved` here is refused: add a photo, then approve.
    """
    if status not in (ProductStatus.DRAFT, ProductStatus.PENDING_REVIEW, ProductStatus.APPROVED):
        raise ValidationFailed(
            "status_invalid", "A new product is a draft, a proposal or approved."
        )
    category = get_category(db, category_id)
    if not category.is_active:
        raise ValidationFailed("category_inactive", "That category is not in use.")
    if brand_id is not None and db.get(Brand, brand_id) is None:
        raise NotFound("brand_not_found", "That brand was not found.")

    refuse_restricted(
        db,
        {"title": {"am": name_am, "en": name_en},
         "description": {"am": description_am, "en": description_en}, "model": {"": model or ""}},
    )  # fmt: skip

    if owner_seller_id is not None:
        # A shop's own listing is described in the shop's own words and has
        # one version (D-114): the category's attribute rules are for the
        # shared catalogue, where many shops compare one product.
        if specs or variants or proposed_by_seller_id is not None:
            raise ValidationFailed(
                "listing_has_one_version", "A shop's own listing has one version, in its own words."
            )
        clean_specs: dict[str, Any] = {}
        clean_variants = [VariantInput(attribute_values={})]
    else:
        if handmade:
            raise ValidationFailed(
                "handmade_listing_only", "Only a shop's own listing is marked handmade."
            )
        rules = attribute_rules(db, category)
        clean_specs = _validate_specs(rules, specs or {})
        clean_variants = _validate_variants(rules, variants)
    link_name = (
        _listing_slug(db, name_en)
        if owner_seller_id is not None and not slug
        # Staff name a product in Latin letters, or give it a link; a shop may write Amharic alone (D-195).
        else _proposed_slug(db, name_am, name_en)
        if proposed_by_seller_id is not None and not slug
        else _unique_product_slug(db, slug or name_en)
    )
    if status == ProductStatus.APPROVED:
        # Checked last, so a request with other mistakes hears about those.
        raise _photo_required()

    product = Product(
        category_id=category.id,
        brand_id=brand_id,
        model=(model or "").strip() or None,
        slug=link_name,
        status=status.value,
        specs=clean_specs,
        proposed_by_seller_id=proposed_by_seller_id,
        proposal_key=proposal_key,
        listing_key=listing_key,
        owner_seller_id=owner_seller_id,
        handmade=handmade,
        created_by_user_id=actor.user_id,
    )
    db.add(product)
    db.flush()
    _set_product_text(db, product.id, "am", name_am, description_am)
    _set_product_text(db, product.id, "en", name_en, description_en)
    for position, variant in enumerate(clean_variants):
        db.add(
            ProductVariant(
                product_id=product.id,
                attribute_values=dict(variant.attribute_values),
                attribute_key=attribute_key(variant.attribute_values),
                model_code=(variant.model_code or "").strip() or None,
                position=position,
            )
        )
    db.flush()
    record_by(
        db, actor, "product.create", "product", product.id,
        after={"slug": product.slug, "status": product.status, "name_en": name_en,
               "variants": len(clean_variants)},
    )  # fmt: skip
    return product


def add_variant(
    db: Session, actor: Actor, product_id: uuid.UUID, variant: VariantInput
) -> ProductVariant:
    product = get_product(db, product_id)
    if product.status in (ProductStatus.MERGED, ProductStatus.ARCHIVED):
        raise Conflict("product_not_editable", "This product can no longer be changed.")
    rules = attribute_rules(db, get_category(db, product.category_id))
    existing = list(
        db.scalars(select(ProductVariant).where(ProductVariant.product_id == product.id))
    )
    # Validate the new variant together with the existing ones, so the
    # "same attributes on every variant" rule covers the whole product.
    _validate_variants(
        rules,
        [VariantInput(attribute_values=v.attribute_values) for v in existing] + [variant],
    )
    row = ProductVariant(
        product_id=product.id,
        attribute_values=dict(variant.attribute_values),
        attribute_key=attribute_key(variant.attribute_values),
        model_code=(variant.model_code or "").strip() or None,
        position=len(existing),
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:  # the database is the referee (G.8 rule 2)
        db.rollback()
        raise Conflict("variant_duplicate", "This product already has that variant.") from exc
    record_by(
        db,
        actor,
        "product.add_variant",
        "product",
        product.id,
        after={"attribute_key": row.attribute_key},
    )
    return row


def update_product_text(
    db: Session,
    actor: Actor,
    product_id: uuid.UUID,
    *,
    name_am: str,
    name_en: str,
    description_am: str,
    description_en: str,
) -> Product:
    product = get_product(db, product_id)
    if product.status == ProductStatus.MERGED:
        raise Conflict("product_not_editable", "This product was merged into another.")
    refuse_restricted(
        db,
        {"title": {"am": name_am, "en": name_en},
         "description": {"am": description_am, "en": description_en}},
    )  # fmt: skip
    before = _product_text(db, product.id)
    _set_product_text(db, product.id, "am", name_am, description_am)
    _set_product_text(db, product.id, "en", name_en, description_en)
    product.updated_at = func.now()
    db.flush()
    after = _product_text(db, product.id)
    # The old words and the new ones, whoever changed them (D-137): only what
    # is different, and the English name, by which the record is found.
    changed = {key for key in after if after[key] != before.get(key)} | {"name_en"}
    record_by(
        db, actor, "product.update_text", "product", product.id,
        before={key: before.get(key) for key in sorted(changed)},
        after={key: after[key] for key in sorted(changed)},
    )  # fmt: skip
    return product


def _product_text(db: Session, product_id: uuid.UUID) -> dict[str, str]:
    """A product's words in both languages, as they are now."""
    rows = db.execute(
        select(
            ProductTranslation.language, ProductTranslation.name, ProductTranslation.description
        ).where(ProductTranslation.product_id == product_id)
    )
    return {
        f"{field}_{language}": value
        for language, name, description in rows
        for field, value in (("name", name), ("description", description))
    }


def _change_status(
    db: Session,
    actor: Actor,
    product: Product,
    new_status: ProductStatus,
    action: str,
    *,
    note: str | None = None,
) -> Product:
    before = {"status": product.status}
    product.status = new_status.value
    if note is not None:
        product.review_note = note.strip() or None
    db.flush()
    record_by(
        db, actor, action, "product", product.id, before=before,
        after={"status": new_status.value, "note": product.review_note},
    )  # fmt: skip
    return product


def _refuse_own_proposal(db: Session, actor: Actor, product: Product, action: str) -> None:
    """D-098: staff never decide on a product their own store proposed or owns."""
    conflict.refuse_conflict(
        db, actor, action=action, target_type="product", target_id=product.id,
        seller_ids=[product.proposed_by_seller_id, product.owner_seller_id],
    )  # fmt: skip


def _photo_required() -> Conflict:
    return Conflict(
        "product_photo_required",
        "A product is approved only with at least one photo. Add a photo first.",
    )


def publish_listing(db: Session, actor: Actor, product: Product) -> Product:
    """A shop's own listing goes live at once, moderated afterwards
    (PROVISIONAL P-114-4, D-114). Like any product, only with a photo
    (D-113); the database refuses it otherwise too."""
    if product.owner_seller_id is None or product.status != ProductStatus.DRAFT:
        raise Conflict("product_not_approvable", "Only a new listing can be published.")
    if visibility.approvable_photo_count(db, product.id) == 0:
        raise _photo_required()
    return _change_status(db, actor, product, ProductStatus.APPROVED, "listing.publish")


def approve_product(db: Session, actor: Actor, product_id: uuid.UUID) -> Product:
    """Publish a draft or a proposal. Only with at least one catalogue photo,
    ready or being prepared (D-113); the database refuses it otherwise too."""
    product = get_product(db, product_id)
    _refuse_own_proposal(db, actor, product, "product.approve")
    if product.status not in (ProductStatus.DRAFT, ProductStatus.PENDING_REVIEW):
        raise Conflict("product_not_approvable", "Only a draft or a proposal can be approved.")
    if visibility.approvable_photo_count(db, product.id) == 0:
        raise _photo_required()
    proposed = product.status == ProductStatus.PENDING_REVIEW
    _change_status(db, actor, product, ProductStatus.APPROVED, "product.approve")
    if proposed:
        _tell_who_proposed(db, product, "seller.product_added", slug=product.slug)
    return product


def archive_product(
    db: Session, actor: Actor, product_id: uuid.UUID, *, note: str | None = None
) -> Product:
    """Take a product out of the catalogue. Also how a proposal is rejected."""
    product = get_product(db, product_id)
    _refuse_own_proposal(db, actor, product, "product.archive")
    if product.status == ProductStatus.MERGED:
        raise Conflict("product_not_editable", "This product was merged into another.")
    takes_down = (
        product.owner_seller_id is not None
        and actor.type == "staff"
        and product.archived_by_staff_at is None
    )
    if takes_down:
        # A shop's own listing is taken down for good: its photos go too (D-137),
        # also when its shop had ended it already.
        product.archived_by_staff_at = datetime.now(UTC)
        copies.queue_for_listing(db, product.id)
    if product.status == ProductStatus.ARCHIVED and not takes_down:
        return product
    proposed = product.status == ProductStatus.PENDING_REVIEW
    _change_status(db, actor, product, ProductStatus.ARCHIVED, "product.archive", note=note)
    if proposed:
        _tell_who_proposed(db, product, "seller.product_declined", note=(note or "").strip())
    return product


def merge_product(db: Session, actor: Actor, source_id: uuid.UUID, into_id: uuid.UUID) -> Product:
    """Merge a duplicate into the surviving product (blueprint D.5, AD-02).

    The duplicate keeps its row and its link name and points at the survivor,
    so old links forward instead of breaking.
    """
    if source_id == into_id:
        raise ValidationFailed("merge_into_self", "A product cannot be merged into itself.")
    # Lock both rows in a fixed order, so two opposite merges cannot deadlock.
    first, second = sorted((source_id, into_id))
    locked = {
        p.id: p
        for p in db.scalars(
            select(Product).where(Product.id.in_([first, second])).with_for_update()
        )
    }
    source, target = locked.get(source_id), locked.get(into_id)
    if source is None or target is None:
        raise NotFound("product_not_found", "That product was not found.")
    _refuse_own_proposal(db, actor, source, "product.merge")
    _refuse_own_proposal(db, actor, target, "product.merge")
    if source.owner_seller_id is not None or target.owner_seller_id is not None:
        # A shop's own listing is that shop's alone (D-114): nothing merges
        # into it, and it never merges into the shared catalogue.
        raise Conflict("product_is_a_listing", "A shop's own listing cannot be merged.")
    if source.status == ProductStatus.MERGED:
        raise Conflict("product_already_merged", "That product was already merged.")
    if target.status != ProductStatus.APPROVED:
        raise Conflict("merge_target_not_approved", "Merge into an approved product.")

    # Moving offers to the survivor means mapping each variant of the duplicate
    # onto a variant of the survivor, and two sellers' offers may then collide.
    # That mapping is not built, so a product that has offers cannot be merged.
    # PROVISIONAL (F-06, D-083), for when it is built: map each variant, move
    # the offers, and where one seller ends up with two offers for the same
    # variant and condition keep the one already on the survivor, remove (not
    # delete) the other, audit both prices and tell the seller.
    #   The engineer's guess at the founder's request; THE FOUNDER MUST CONFIRM
    #   OR CHANGE IT BEFORE MARKX GOES LIVE.
    has_offers = db.scalar(
        select(func.count())
        .select_from(Offer)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .where(ProductVariant.product_id == source.id)
    )
    if has_offers:
        raise Conflict("product_has_offers", "This product has offers and cannot be merged yet.")

    # Keep what people searched for: the duplicate's names become aliases.
    names = list(
        db.scalars(
            select(ProductTranslation.name).where(ProductTranslation.product_id == source.id)
        )
    )
    aliases = list(
        db.scalars(select(ProductAlias.alias).where(ProductAlias.product_id == source.id))
    )
    for text in names + aliases:
        add_alias(db, actor, target.id, text, audit=False, ignore_duplicate=True)

    # Anything that already pointed at the duplicate now points at the survivor.
    for earlier in db.scalars(select(Product).where(Product.merged_into_id == source.id)):
        earlier.merged_into_id = target.id
    before = {"status": source.status}
    source.status = ProductStatus.MERGED.value
    source.merged_into_id = target.id
    db.flush()
    record_by(
        db, actor, "product.merge", "product", source.id, before=before,
        after={"status": "merged", "merged_into_id": str(target.id)},
    )  # fmt: skip
    if before["status"] == ProductStatus.PENDING_REVIEW:
        _tell_who_proposed(db, source, "seller.product_merged", slug=target.slug)
    return source


def add_alias(
    db: Session,
    actor: Actor,
    product_id: uuid.UUID,
    alias: str,
    *,
    audit: bool = True,
    ignore_duplicate: bool = False,
) -> ProductAlias | None:
    """A search synonym or local nickname for one product."""
    normalized = normalize_text(alias)
    if not normalized:
        raise ValidationFailed("alias_empty", "Enter a word or phrase.")
    existing = db.scalar(
        select(ProductAlias).where(
            ProductAlias.product_id == product_id, ProductAlias.normalized == normalized
        )
    )
    if existing is not None:
        if ignore_duplicate:
            return existing
        raise Conflict("alias_exists", "This product already has that alias.")
    row = ProductAlias(
        product_id=product_id,
        alias=alias.strip(),
        normalized=normalized,
        script=detect_script(alias),
    )
    db.add(row)
    db.flush()
    if audit:
        record_by(db, actor, "product.add_alias", "product", product_id, after={"alias": row.alias})
    return row


def remove_alias(db: Session, actor: Actor, product_id: uuid.UUID, alias_id: uuid.UUID) -> None:
    row = db.scalar(
        select(ProductAlias).where(
            ProductAlias.id == alias_id, ProductAlias.product_id == product_id
        )
    )
    if row is None:
        raise NotFound("alias_not_found", "That alias was not found.")
    record_by(db, actor, "product.remove_alias", "product", product_id, before={"alias": row.alias})
    db.delete(row)
