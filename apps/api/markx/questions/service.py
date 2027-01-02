"""Ask the shop before buying (D-172).

A buyer asks through MarkX: one question about one product to one shop that sells it. The shop
never sees who asks, and the buyer sees the shop's number after an order was accepted, as before.
Question and answer then stand on the product's page, without a name, unless the buyer chose "only
for me"; there they stay when who asked is forgotten.

* **Words that lead elsewhere are not taken,** in a question or in an answer: a number, an address,
  a website, a name in a messenger (`core/public_words.py`). Nor what is never sold on MarkX.
* **A question waits** while it has no answer and staff have not taken it down. The time that counts
  against the shop is that of its own days (`sellers/opening.py`), from its return when it was away.
* **Limits against nuisance** (`questions.*` in the settings, PROVISIONAL): for one person, for one
  product, for one shop; and one question at a time to one shop about one product.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Select, and_, delete, exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from markx.accounts.models import User
from markx.accounts.permissions import SELLER_PERMISSIONS, SellerCapability
from markx.audit.service import Actor, record_by
from markx.catalog import visibility
from markx.catalog.models import Product, ProductTranslation, ProductVariant
from markx.catalog.selectors import resolve_merged
from markx.catalog.service import find_restricted_term
from markx.core import settings_store
from markx.core.brand import BRAND
from markx.core.errors import Conflict, NotFound, PermissionDenied, RateLimited, ValidationFailed
from markx.core.ids import uuid7
from markx.core.public_words import leads_elsewhere
from markx.notifications import service as notifications
from markx.notifications.models import Notification
from markx.notifications.question_texts import ANSWERED, ASKED, WAITS
from markx.offers import reminders
from markx.offers.models import Offer, OfferStatus
from markx.questions.models import ProductQuestion
from markx.saying_no import hidden, refusals
from markx.saying_no import service as saying_no
from markx.sellers import opening
from markx.sellers.models import Seller, SellerMember, SellerStatus, Store
from markx.trust import conflict
from markx.trust.models import Report, ReportTarget

DAY = timedelta(days=1)


def _now() -> datetime:
    return datetime.now(UTC)


# -- the product's page ----------------------------------------------------------------------


def shown_product(db: Session, slug: str) -> Product:
    """The product of this page, as buyers see it; a merged one is the one it became."""
    product = db.scalar(select(Product).where(Product.slug == slug))
    if product is not None:
        product = resolve_merged(db, product)
    if product is None or not visibility.is_shown(db, product):
        raise NotFound("product_not_found", "That product was not found.")
    return product


def _family(product: Product) -> Select[Any]:
    """This product and every one that was merged into it."""
    family = select(Product.id).where(Product.id == product.id).cte("family", recursive=True)
    family = family.union_all(select(Product.id).where(Product.merged_into_id == family.c.id))
    return select(family.c.id)


def _sells() -> Any:
    """On `Seller` and `Offer`: buyers see an offer of this shop now, sold out or not."""
    return and_(
        Offer.status == OfferStatus.ACTIVE,
        Seller.status == SellerStatus.ACTIVE,
        Seller.bill_paused_at.is_(None),
    )


def standing(db: Session, product: Product, *, limit: int) -> list[dict[str, Any]]:
    """What everybody reads on the product's page: questions with their answers, the newest answer
    first, of shops that trade."""
    rows = db.execute(
        select(ProductQuestion, Store.name, Store.slug)
        .join(Seller, Seller.id == ProductQuestion.seller_id)
        .join(Store, Store.seller_id == Seller.id)
        .where(
            ProductQuestion.product_id.in_(_family(product)),
            ProductQuestion.answered_at.is_not(None),
            ProductQuestion.taken_down_at.is_(None),
            ProductQuestion.only_for_me.is_(False),
            Seller.status == SellerStatus.ACTIVE,
            hidden.not_hidden(db, Seller.id),
            hidden.readable(db, ProductQuestion.asker_user_id),
            ProductQuestion.id.not_in(hidden.seen(db).questions),
        )
        .order_by(ProductQuestion.answered_at.desc(), ProductQuestion.id.desc())
        .limit(limit)
    ).all()
    return [_out(question, name, slug) for question, name, slug in rows]


def mine(db: Session, user: User, product: Product) -> list[dict[str, Any]]:
    """What this person asked about this product, also what waits and what is only for them."""
    rows = db.execute(
        select(ProductQuestion, Store.name, Store.slug)
        .join(Store, Store.seller_id == ProductQuestion.seller_id)
        .where(
            ProductQuestion.asker_user_id == user.id,
            ProductQuestion.product_id.in_(_family(product)),
        )
        .order_by(ProductQuestion.created_at.desc(), ProductQuestion.id.desc())
        .limit(20)
    ).all()
    return [
        {
            **_out(question, name, slug),
            # Taken down, it is gone from every page; that it is, whoever asked reads here.
            **({"answer": None} if question.taken_down_at is not None else {}),
            "only_for_me": question.only_for_me,
            "taken_down": question.taken_down_at is not None,
        }
        for question, name, slug in rows
    ]


def _out(question: ProductQuestion, store_name: str, store_slug: str) -> dict[str, Any]:
    return {
        "id": question.id,
        "question": question.body,
        "answer": question.answer,
        "asked_at": question.created_at,
        "answered_at": question.answered_at,
        "store_name": store_name,
        "store_slug": store_slug,
    }


# -- asking ----------------------------------------------------------------------------------


def checked(db: Session, words: str, field: str) -> str:
    """The words of a question or an answer, or why they are not taken."""
    words = words.strip()
    if leads_elsewhere(words):
        raise ValidationFailed(
            "question_leads_elsewhere",
            "No phone number, website or name in a messenger, please. Ask and answer here.",
            details={"field": field},
        )
    term = find_restricted_term(db, words)
    if term is not None:
        raise ValidationFailed(
            "restricted_goods",
            f"This is on the list of things never sold on {BRAND}.",
            details={"term": term.term, "field": field},
        )
    return words


def ask(
    db: Session, user: User, slug: str, *, store_slug: str, words: str, only_for_me: bool,
    idempotency_key: str,
) -> ProductQuestion:  # fmt: skip
    product = shown_product(db, slug)
    # Whoever asks waits for themselves here, so two taps are one question and no limit is
    # passed twice at once.
    db.execute(select(User.id).where(User.id == user.id).with_for_update(key_share=True))
    before = db.scalar(
        select(ProductQuestion).where(
            ProductQuestion.asker_user_id == user.id,
            ProductQuestion.idempotency_key == idempotency_key,
        )
    )
    if before is not None:
        return before
    seller = db.scalar(
        select(Seller)
        .join(Store, Store.seller_id == Seller.id)
        .join(Offer, Offer.seller_id == Seller.id)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .where(
            Store.slug == store_slug,
            ProductVariant.product_id == product.id,
            ProductVariant.is_active,
            Seller.verification_level >= settings_store.get_int(db, "sellers.min_level_to_publish"),
            _sells(),
        )
        .limit(1)
    )
    if seller is None:
        raise NotFound("question_shop_not_found", "This shop does not sell the product any more.")
    if db.scalar(
        select(SellerMember.id).where(
            SellerMember.seller_id == seller.id,
            SellerMember.user_id == user.id,
            SellerMember.is_active,
        )
    ):
        raise PermissionDenied("own_store_question", "You cannot ask a shop you work for.")
    from markx.orders import number  # it reads questions, through the bot

    who = refusals.Buyer(user.id, frozenset([number.number_ref(user.phone)] if user.phone else []))
    if refusals.who_refuse(db, who, {seller.id}):
        raise PermissionDenied(
            "shop_takes_no_questions_from_you", "This shop takes no questions from you."
        )
    body = checked(db, words, "question")
    now = _now()
    _refuse_too_many(db, user, product, seller, now)
    question = ProductQuestion(
        id=uuid7(), product_id=product.id, seller_id=seller.id, asker_user_id=user.id, body=body,
        only_for_me=only_for_me, idempotency_key=idempotency_key, created_at=now,
    )  # fmt: skip
    try:
        with db.begin_nested():
            db.add(question)
            db.flush()
    except IntegrityError as same_moment:
        # Staff put this person's earlier question back at the same moment.
        raise Conflict(
            "question_waits", "This shop has not answered your last question about it yet."
        ) from same_moment
    for member in _whom_to_tell(db, seller.id):
        notifications.notify(
            db, member, ASKED, {"seller_id": str(seller.id), "question_id": str(question.id)}
        )
    return question


def _refuse_too_many(
    db: Session, user: User, product: Product, seller: Seller, now: datetime
) -> None:
    lately = ProductQuestion.created_at > now - DAY
    of_mine = ProductQuestion.asker_user_id == user.id
    about_it = ProductQuestion.product_id == product.id
    all_, about, here, waits = db.execute(
        select(
            func.count().filter(of_mine, lately),
            func.count().filter(of_mine, lately, about_it),
            func.count().filter(ProductQuestion.seller_id == seller.id, lately),
            func.count().filter(
                of_mine, about_it, ProductQuestion.seller_id == seller.id, waiting()
            ),
        ).where(or_(of_mine, and_(ProductQuestion.seller_id == seller.id, lately)))
    ).one()
    if waits:
        raise Conflict(
            "question_waits", "This shop has not answered your last question about it yet."
        )
    if about >= settings_store.get_int(db, "questions.per_product_a_day"):
        raise RateLimited(
            "question_limit_product", "You asked much about this product today. Come back tomorrow."
        )
    if all_ >= settings_store.get_int(db, "questions.per_person_a_day"):
        raise RateLimited(
            "question_limit_person", "You asked many questions today. Come back tomorrow."
        )
    if here >= settings_store.get_int(db, "questions.per_shop_a_day"):
        raise RateLimited(
            "question_limit_shop", "This shop got many questions today. Come back tomorrow."
        )


def _whom_to_tell(db: Session, seller_id: uuid.UUID) -> list[uuid.UUID]:
    """Whoever hears of the shop's orders."""
    roles = [role.value for role in SELLER_PERMISSIONS[SellerCapability.HANDLE_ORDERS]]
    return list(
        db.scalars(
            select(SellerMember.user_id)
            .where(
                SellerMember.seller_id == seller_id,
                SellerMember.is_active,
                SellerMember.role.in_(roles),
            )
            .order_by(SellerMember.created_at, SellerMember.id)
        )
    )


# -- the shop --------------------------------------------------------------------------------


def waiting() -> Any:
    """On `ProductQuestion`: it has no answer, and one is still to come."""
    return and_(ProductQuestion.answered_at.is_(None), ProductQuestion.taken_down_at.is_(None))


def of_shop(
    db: Session,
    seller_id: uuid.UUID,
    *,
    language: str,
    before: uuid.UUID | None,
    limit: int,
    shown: int,
) -> dict[str, Any]:
    """The shop's page: what waits, the longest first, and then what it answered. Never who."""
    columns = (ProductQuestion, Product.slug)
    of_it = (ProductQuestion.seller_id == seller_id, ProductQuestion.taken_down_at.is_(None))
    joined = select(*columns).join(Product, Product.id == ProductQuestion.product_id)
    waits = db.execute(
        joined.where(ProductQuestion.seller_id == seller_id, waiting())
        .order_by(ProductQuestion.created_at, ProductQuestion.id)
        .limit(shown)
    ).all()
    done = joined.where(*of_it, ProductQuestion.answered_at.is_not(None))
    if before is not None:
        done = done.where(ProductQuestion.id < before)
    answered = db.execute(done.order_by(ProductQuestion.id.desc()).limit(limit)).all()
    names = product_names(db, {q.product_id for q, _ in [*waits, *answered]}, language)

    def row(question: ProductQuestion, slug: str) -> dict[str, Any]:
        return {
            "id": question.id,
            "question": question.body,
            "answer": question.answer,
            "asked_at": question.created_at,
            "answered_at": question.answered_at,
            "only_for_me": question.only_for_me,
            "product_name": names.get(question.product_id, ""),
            "product_slug": slug,
        }

    return {
        "waiting": [row(question, slug) for question, slug in waits],
        "waiting_count": waiting_count(db, seller_id),
        "answered": [row(question, slug) for question, slug in answered],
    }


WAITING_SHOWN = 100


def waiting_count(db: Session, seller_id: uuid.UUID) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(ProductQuestion)
            .where(ProductQuestion.seller_id == seller_id, waiting())
        )
        or 0
    )


def product_names(db: Session, ids: set[uuid.UUID], language: str) -> dict[uuid.UUID, str]:
    found: dict[uuid.UUID, dict[str, str]] = {}
    for product_id, lang, name in db.execute(
        select(
            ProductTranslation.product_id, ProductTranslation.language, ProductTranslation.name
        ).where(ProductTranslation.product_id.in_(ids))
    ):
        found.setdefault(product_id, {})[lang] = name
    return {key: names.get(language) or next(iter(names.values())) for key, names in found.items()}


def answer(
    db: Session, actor: Actor, seller: Seller, question_id: uuid.UUID, *, words: str,
    again: bool,
) -> ProductQuestion:  # fmt: skip
    """The shop's answer. `again`: it may correct the one it gave, on the website; the buyer hears
    of the first one only."""
    question = db.scalar(
        select(ProductQuestion)
        .where(ProductQuestion.id == question_id, ProductQuestion.seller_id == seller.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if question is None or question.taken_down_at is not None:
        raise NotFound("question_not_found", "That question is not there any more.")
    if seller.status != SellerStatus.ACTIVE:
        # A shop that MarkX has suspended writes to nobody.
        raise Conflict("seller_not_active", "Your store must be active for this.")
    first = question.answer is None
    if not first and not again:
        raise Conflict("question_answered", "This question already has an answer.")
    said = checked(db, words, "answer")
    if question.answer == said:
        return question
    before = question.answer
    question.answer, question.answered_by_user_id = said, actor.user_id
    if first:
        question.answered_at = _now()
        if question.asker_user_id is not None:
            slug = db.scalar(select(Product.slug).where(Product.id == question.product_id))
            notifications.notify(
                db, question.asker_user_id, ANSWERED,
                {"question_id": str(question.id), "product_slug": slug},
            )  # fmt: skip
    db.flush()
    # Written down for the shop: at this very moment MarkX wrote to whoever had asked, so a row that
    # names the question would say who it was to whoever may read the audit log.
    record_by(
        db, actor, "question.answer" if first else "question.answer_changed", "seller", seller.id,
        before=None if first else {"answer": before},
        after={"answer": said},
    )  # fmt: skip
    return question


# -- the bot ---------------------------------------------------------------------------------


def question_of(db: Session, question_id: uuid.UUID) -> tuple[ProductQuestion, Seller] | None:
    row = db.execute(
        select(ProductQuestion, Seller)
        .join(Seller, Seller.id == ProductQuestion.seller_id)
        .where(ProductQuestion.id == question_id)
    ).first()
    return (row[0], row[1]) if row is not None else None


# -- questions that wait too long ------------------------------------------------------------


def waits_too_long(db: Session, now: datetime) -> Any:
    """On `ProductQuestion` and `Seller`: no answer for longer than `questions.waits_after_hours`
    of the days on which the shop is open. While a shop is away for days that it said, before it
    came back, and before staff let it sell again, nothing counts; nor does a question about a
    product that nobody sees any more."""
    hours = settings_store.get_int(db, "questions.waits_after_hours")
    became = aliased(Product)
    shown_now = select(Product.id).where(visibility.shown_to_buyers())
    return and_(
        waiting(),
        Seller.status == SellerStatus.ACTIVE,
        or_(Seller.away_since.is_(None), Seller.away_by == opening.BY_MARKX),
        exists().where(
            Product.id == ProductQuestion.product_id,
            or_(
                visibility.shown_to_buyers(),
                exists().where(became.id == Product.merged_into_id, became.id.in_(shown_now)),
            ),
        ),
        func.greatest(ProductQuestion.created_at, Seller.returned_at, Seller.reinstated_at)
        < opening.hours_ago(db, now, hours, Seller.id),
    )


def tell_who_waits(db: Session, now: datetime) -> int:
    """Scheduled job: whoever asked is told once that the shop has not answered yet, by day only.
    Returns how many people."""
    if not reminders.may_send(now):
        return 0
    rows = db.scalars(
        select(ProductQuestion)
        .join(Seller, Seller.id == ProductQuestion.seller_id)
        .where(
            waits_too_long(db, now),
            ProductQuestion.wait_told_at.is_(None),
            ProductQuestion.asker_user_id.is_not(None),
        )
        .order_by(ProductQuestion.id)
        .limit(200)
        .with_for_update(of=ProductQuestion, skip_locked=True)
    ).all()
    for question in rows:
        question.wait_told_at = now
        assert question.asker_user_id is not None
        slug = db.scalar(select(Product.slug).where(Product.id == question.product_id))
        notifications.notify(
            db, question.asker_user_id, WAITS,
            {"question_id": str(question.id), "product_slug": slug,
             "count": other_shops(db, question.product_id, question.seller_id)},
        )  # fmt: skip
    return len(rows)


def other_shops(db: Session, product_id: uuid.UUID, but: uuid.UUID) -> int:
    """How many other shops have the same product and take an order for it now."""
    product = db.get(Product, product_id)
    if product is not None:
        product_id = resolve_merged(db, product).id
    return int(
        db.scalar(
            reminders.sells_now(product_id, func.count(Seller.id.distinct())).where(
                Seller.id != but
            )
        )
        or 0
    )


# -- staff -----------------------------------------------------------------------------------


def for_staff(
    db: Session, *, which: str, language: str, before: uuid.UUID | None, limit: int,
    only: uuid.UUID | None = None,
) -> list[dict[str, Any]]:  # fmt: skip
    """The newest questions first. Never who asked. `only`: the one that a report is about."""
    query = _staff_query().order_by(ProductQuestion.id.desc()).limit(limit)
    if only is not None:
        return _staff_rows(db, query.where(ProductQuestion.id == only), language)
    query = query.where(
        {
            "waiting": waiting(),
            "answered": and_(
                ProductQuestion.answered_at.is_not(None), ProductQuestion.taken_down_at.is_(None)
            ),
            "taken_down": ProductQuestion.taken_down_at.is_not(None),
        }[which]
    )
    if before is not None:
        query = query.where(ProductQuestion.id < before)
    return _staff_rows(db, query, language)


def one_for_staff(db: Session, question_id: uuid.UUID, *, language: str) -> dict[str, Any]:
    (row,) = _staff_rows(db, _staff_query().where(ProductQuestion.id == question_id), language)
    return row


def _staff_query() -> Select[Any]:
    columns: tuple[Any, ...] = (ProductQuestion, Product.slug, Store.name, Store.slug)
    return (
        select(*columns)
        .join(Product, Product.id == ProductQuestion.product_id)
        .join(Store, Store.seller_id == ProductQuestion.seller_id)
    )


def _staff_rows(db: Session, query: Select[Any], language: str) -> list[dict[str, Any]]:
    rows = db.execute(query).all()
    names = product_names(db, {row[0].product_id for row in rows}, language)
    return [
        {
            **_out(question, name, slug),
            "only_for_me": question.only_for_me,
            "product_name": names.get(question.product_id, ""),
            "product_slug": product_slug,
            "taken_down_at": question.taken_down_at,
            "taken_down_reason": question.taken_down_reason,
        }
        for question, product_slug, name, slug in rows
    ]


def take_down(
    db: Session, actor: Actor, question_id: uuid.UUID, *, reason: str | None
) -> ProductQuestion:
    """Question and answer go from every page, or, with no reason, come back."""
    question = db.scalar(
        select(ProductQuestion).where(ProductQuestion.id == question_id).with_for_update()
    )
    if question is None:
        raise NotFound("question_not_found", "That question is not there any more.")
    conflict.refuse_conflict(
        db, actor, action="question.take_down" if reason else "question.put_back",
        target_type="product_question", target_id=question.id, seller_ids=[question.seller_id],
    )  # fmt: skip
    conflict.refuse_own_question(actor, question.asker_user_id)
    if (question.taken_down_at is not None) == bool(reason):
        return question  # pressed twice
    if (
        reason is None
        and question.answered_at is None
        and question.asker_user_id is not None
        # It waits again: not beside another one of the same person.
        and db.scalar(
            select(ProductQuestion.id).where(
                ProductQuestion.asker_user_id == question.asker_user_id,
                ProductQuestion.product_id == question.product_id,
                ProductQuestion.seller_id == question.seller_id,
                waiting(),
            )
        )
    ):
        raise Conflict("question_waits", "The same person has asked this shop again since.")
    question.taken_down_at = _now() if reason else None
    question.taken_down_by_user_id = actor.user_id if reason else None
    question.taken_down_reason = reason
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError as same_moment:
        raise Conflict(
            "question_waits", "The same person has asked this shop again since."
        ) from same_moment
    record_by(
        db, actor, "question.take_down" if reason else "question.put_back", "product_question",
        question.id, after={"reason": reason},
    )  # fmt: skip
    return question


# -- the daily clean-up ----------------------------------------------------------------------


def forget_askers(db: Session, now: datetime) -> int:
    """Who asked is forgotten after `questions.asker_kept_days`; the words stay. A question that
    still waits then is not told of any more. What else would tell it goes too: the messages that
    the person got about the question, and that it was they who reported it."""
    kept = timedelta(days=settings_store.get_int(db, "questions.asker_kept_days"))
    old = db.execute(
        select(ProductQuestion.id, ProductQuestion.asker_user_id)
        .where(ProductQuestion.asker_user_id.is_not(None), ProductQuestion.created_at < now - kept)
        .order_by(ProductQuestion.id)
        .with_for_update()
    ).all()
    for start in range(0, len(old), 500):
        ids = [row.id for row in old[start : start + 500]]
        askers = {row.asker_user_id for row in old[start : start + 500]}
        named = [str(one) for one in ids]
        saying_no.keep_hidden_without_a_name(db, ids)
        saying_no.forget_who_asked(db, ids)
        for values in (
            delete(Notification).where(
                Notification.user_id.in_(askers),
                Notification.template.in_((ANSWERED, WAITS)),
                Notification.params["question_id"].astext.in_(named),
            ),
            delete(Notification).where(
                Notification.user_id.in_(askers),
                Notification.template == "report.resolved",
                Notification.params["target_id"].astext.in_(named),
            ),
            update(Report)
            .where(
                Report.target_type == ReportTarget.QUESTION,
                Report.target_id.in_(ids),
                Report.reporter_user_id.in_(askers),
            )
            .values(reporter_user_id=None),
            # Last: what somebody has hidden stays hidden (D-216).
            update(ProductQuestion).where(ProductQuestion.id.in_(ids)).values(asker_user_id=None),
        ):
            db.execute(values.execution_options(synchronize_session=False))
    return len(old)
