"""Hiding, bringing back, and a shop that says no (D-216)."""

from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, delete, func, null, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from markx.accounts.models import User
from markx.audit.service import Actor, record_by
from markx.catalog.models import ProductTranslation
from markx.core import settings_store
from markx.core.brand import BRAND
from markx.core.errors import Conflict, NotFound, PermissionDenied
from markx.core.phone import mask_phone
from markx.offers.models import Offer
from markx.orders import number
from markx.orders.models import Cart, CartItem, Order, SellerOrder
from markx.orders.status import contact_visible
from markx.questions.models import ProductQuestion
from markx.saying_no import hidden, refusals
from markx.saying_no.hidden import Owner
from markx.saying_no.models import BuyerRefusal, HiddenShop, HiddenWriter
from markx.sellers.models import Seller, SellerMember, SellerStatus, Store
from markx.trust.models import Review, ReviewStatus

# PROVISIONAL (P-216-1): so many shops, and so many people, one person hides.
MOST = 200
# So far back a shop that shuts out many is looked at.
LATELY = timedelta(days=30)


def _now() -> datetime:
    return datetime.now(UTC)


# -- what one person does not want to see -------------------------------------------------------


def _room(db: Session, table: type[HiddenShop] | type[HiddenWriter], owner: Owner) -> None:
    if (db.scalar(select(func.count()).select_from(table).where(owner.of(table))) or 0) >= MOST:
        raise Conflict("hidden_full", "You have hidden very many. Bring some of them back first.")


def hide_shop(db: Session, owner: Owner, slug: str, cart: Cart | None) -> int:
    """Hide it, twice is once. What lies in the cart from there goes out of it (PROVISIONAL, P-216-2).
    Returns how many lines went."""
    seller_id = db.scalar(
        select(Store.seller_id)
        .join(Seller, Seller.id == Store.seller_id)
        .where(Store.slug == slug, Seller.status == SellerStatus.ACTIVE)
    )
    if seller_id is None:
        raise NotFound("store_not_found", "That store was not found.")
    if owner.user_id is not None and db.scalar(
        select(SellerMember.id).where(
            SellerMember.seller_id == seller_id, SellerMember.user_id == owner.user_id,
            SellerMember.is_active,
        )
    ):  # fmt: skip
        raise PermissionDenied("own_store_hidden", "You cannot hide a shop you work for.")
    _room(db, HiddenShop, owner)
    db.execute(
        pg_insert(HiddenShop)
        .values(user_id=owner.user_id, browser_hash=owner.browser_hash, seller_id=seller_id)
        .on_conflict_do_nothing()
    )
    hidden.looked_again()
    if cart is None:
        return 0
    gone = db.execute(
        delete(CartItem)
        .where(
            CartItem.cart_id == cart.id,
            CartItem.offer_id.in_(select(Offer.id).where(Offer.seller_id == seller_id)),
        )
        .returning(CartItem.id)
        .execution_options(synchronize_session=False)
    ).all()
    return len(gone)


def hide_writer(db: Session, owner: Owner, *, review_id: uuid.UUID | None, question_id: uuid.UUID | None) -> None:  # fmt: skip
    """Nothing more from whoever wrote this. Nobody learns who it is."""
    if review_id is not None:
        found: Any = db.execute(
            select(Review.buyer_user_id, Review.product_id).where(
                Review.id == review_id, Review.moderation_status == ReviewStatus.PUBLISHED
            )
        ).one_or_none()
    else:
        found = db.execute(
            select(ProductQuestion.asker_user_id, ProductQuestion.product_id).where(
                ProductQuestion.id == question_id, ProductQuestion.taken_down_at.is_(None),
                ProductQuestion.only_for_me.is_(False), ProductQuestion.answered_at.is_not(None),
            )
        ).one_or_none()  # fmt: skip
    if found is None:
        raise NotFound("words_not_found", "That was not found.")
    writer, product_id = found
    if writer is not None and writer == owner.user_id:
        raise PermissionDenied("own_words_hidden", "You wrote this yourself.")
    _room(db, HiddenWriter, owner)
    forgotten = writer is None
    had = hidden.of(db, owner)
    if forgotten and (question_id in had.questions or review_id in had.reviews):
        return
    db.execute(
        pg_insert(HiddenWriter)
        .values(
            user_id=owner.user_id, browser_hash=owner.browser_hash, product_id=product_id,
            writer_user_id=writer,
            # Who asked is forgotten after 90 days (D-172): then it is this question alone.
            question_id=question_id if forgotten else None, review_id=review_id if forgotten else None,
        )
        .on_conflict_do_nothing()
    )  # fmt: skip
    hidden.looked_again()


def everything(db: Session, owner: Owner, language: str) -> dict[str, Any]:
    """The list that brings them back, the newest first."""
    shops = db.execute(
        select(HiddenShop.id, HiddenShop.created_at, Store.slug, Store.name)
        .join(Store, Store.seller_id == HiddenShop.seller_id)
        .where(owner.of(HiddenShop))
        .order_by(HiddenShop.created_at.desc(), HiddenShop.id)
    ).all()
    people = db.execute(
        select(HiddenWriter.id, HiddenWriter.created_at, HiddenWriter.product_id)
        .outerjoin(ProductQuestion, ProductQuestion.id == HiddenWriter.question_id)
        .outerjoin(Review, Review.id == HiddenWriter.review_id)
        .where(
            owner.of(HiddenWriter),
            # What nobody has ever read says nothing here either: that somebody asked, or wrote it.
            or_(HiddenWriter.question_id.is_(None), ProductQuestion.answered_at.is_not(None)),
            or_(
                HiddenWriter.review_id.is_(None),
                Review.moderation_status == ReviewStatus.PUBLISHED,
            ),
        )
        .order_by(HiddenWriter.created_at.desc(), HiddenWriter.id)
    ).all()
    names: dict[uuid.UUID, str] = {}
    for product_id, lang, name in db.execute(
        select(
            ProductTranslation.product_id, ProductTranslation.language, ProductTranslation.name
        ).where(ProductTranslation.product_id.in_({row.product_id for row in people}))
    ):
        if name and (lang == language or product_id not in names):
            names[product_id] = name
    return {
        "shops": [
            {"id": row.id, "store_slug": row.slug, "store_name": row.name, "hidden_at": row.created_at}
            for row in shops
        ],
        "people": [
            {"id": row.id, "product_name": names.get(row.product_id, ""), "hidden_at": row.created_at}
            for row in people
        ],
    }  # fmt: skip


def bring_back(db: Session, owner: Owner, hidden_id: uuid.UUID) -> None:
    gone = [
        db.execute(
            delete(table).where(table.id == hidden_id, owner.of(table)).returning(table.id)
        ).all()
        for table in (HiddenShop, HiddenWriter)
    ]
    if not any(gone):
        raise NotFound("hidden_not_found", "That was not found. It may be back already.")
    hidden.looked_again()


def bring_shop_back(db: Session, owner: Owner, slug: str) -> None:
    """From the shop's own page."""
    db.execute(
        delete(HiddenShop)
        .where(
            owner.of(HiddenShop),
            HiddenShop.seller_id.in_(select(Store.seller_id).where(Store.slug == slug)),
        )
        .execution_options(synchronize_session=False)
    )
    hidden.looked_again()


def hides(db: Session, owner: Owner) -> bool:
    return bool(hidden.of(db, owner))


def into_the_account(db: Session, user_id: uuid.UUID, browser_token: str) -> None:
    """Somebody signs in: what this browser had hidden is theirs from now on, as with the cart. Not what
    they wrote themselves, nor a shop that they work for."""
    here = Owner(browser_hash=hidden.browser_ref(browser_token))
    own = select(SellerMember.seller_id).where(
        SellerMember.user_id == user_id, SellerMember.is_active
    )
    shops = select(HiddenShop.seller_id).where(
        here.of(HiddenShop), HiddenShop.seller_id.not_in(own)
    )
    for seller_id in db.scalars(shops).all():
        db.execute(
            pg_insert(HiddenShop)
            .values(user_id=user_id, seller_id=seller_id)
            .on_conflict_do_nothing()
        )
    rows = db.execute(
        select(
            HiddenWriter.writer_user_id, HiddenWriter.question_id, HiddenWriter.review_id,
            HiddenWriter.product_id,
        ).where(here.of(HiddenWriter))
    ).all()  # fmt: skip
    had = hidden.of(db, Owner(user_id=user_id))
    for writer, question_id, review_id, product_id in rows:
        # Words without a writer stand there once, as a writer does by the rule of the table.
        if writer != user_id and question_id not in had.questions and review_id not in had.reviews:
            db.execute(
                pg_insert(HiddenWriter)
                .values(
                    user_id=user_id, writer_user_id=writer, question_id=question_id,
                    review_id=review_id, product_id=product_id,
                )
                .on_conflict_do_nothing()
            )  # fmt: skip
    for table in (HiddenShop, HiddenWriter):
        db.execute(delete(table).where(here.of(table)).execution_options(synchronize_session=False))
    # As where a shop is hidden (P-216-2): nothing of it stays in the cart.
    db.execute(
        delete(CartItem)
        .where(
            CartItem.cart_id.in_(select(Cart.id).where(Cart.user_id == user_id)),
            CartItem.offer_id.in_(
                select(Offer.id).where(
                    Offer.seller_id.in_(hidden.of(db, Owner(user_id=user_id)).shops)
                )
            ),
        )
        .execution_options(synchronize_session=False)
    )


def keep_hidden_without_a_name(
    db: Session, question_ids: Collection[uuid.UUID], review_ids: Collection[uuid.UUID] = ()
) -> None:
    """Who wrote this is about to be forgotten: a question after some time (`questions.forget_askers`), and
    everything with an account that is deleted. For whoever hid that person the words stand on the list by
    themselves from now on, and nothing says any more whose they were."""
    of = HiddenWriter
    rows = [
        {"user_id": row.user_id, "browser_hash": row.browser_hash, "product_id": row.product_id}
        | {"question_id": row.question_id, "review_id": row.review_id}
        for query in (
            select(
                of.user_id, of.browser_hash, ProductQuestion.product_id,
                ProductQuestion.id.label("question_id"), null().label("review_id"),
            )
            .join(ProductQuestion, ProductQuestion.asker_user_id == of.writer_user_id)
            .where(ProductQuestion.id.in_(question_ids), ProductQuestion.only_for_me.is_(False)),
            select(
                of.user_id, of.browser_hash, Review.product_id,
                null().label("question_id"), Review.id.label("review_id"),
            )
            .join(Review, Review.buyer_user_id == of.writer_user_id)
            .where(Review.id.in_(review_ids)),
        )
        for row in db.execute(query)
    ]  # fmt: skip
    if rows:
        db.execute(pg_insert(HiddenWriter), rows)


def forget_who_asked(db: Session, question_ids: Collection[uuid.UUID]) -> None:
    """A shop goes on saying no to them; that it was this question, nobody knows any more (D-172)."""
    db.execute(
        update(BuyerRefusal)
        .where(BuyerRefusal.question_id.in_(question_ids))
        .values(question_id=None)
        .execution_options(synchronize_session=False)
    )


def forget_a_writer(db: Session, user_id: uuid.UUID) -> None:
    """Their account is deleted, and their words stay."""
    questions = db.scalars(
        select(ProductQuestion.id).where(ProductQuestion.asker_user_id == user_id)
    ).all()
    reviews = db.scalars(select(Review.id).where(Review.buyer_user_id == user_id)).all()
    keep_hidden_without_a_name(db, questions, reviews)


def forget_browsers(db: Session, now: datetime) -> int:
    """A browser without an account keeps its list for a year after it hid something last, as it keeps its
    cookie; then nobody could find it again."""
    old = now - timedelta(days=settings_store.get_int(db, "auth.known_browser_days"))
    count = 0
    for table in (HiddenShop, HiddenWriter):
        lately = select(table.browser_hash).where(
            table.browser_hash.is_not(None), table.created_at > old
        )
        count += len(
            db.execute(
                delete(table)
                .where(table.browser_hash.is_not(None), table.browser_hash.not_in(lately))
                .returning(table.id)
                .execution_options(synchronize_session=False)
            ).all()
        )
    return count


# -- a shop that says no ------------------------------------------------------------------------


def _who_ordered(db: Session, seller_id: uuid.UUID, seller_order_id: uuid.UUID) -> tuple[uuid.UUID | None, bytes | None]:  # fmt: skip
    row = db.execute(
        select(Order.buyer_user_id, Order.guest_phone, Order.confirmed_phone_hash, User.phone)
        .join(SellerOrder, SellerOrder.order_id == Order.id)
        .outerjoin(User, User.id == Order.buyer_user_id)
        .where(SellerOrder.id == seller_order_id, SellerOrder.seller_id == seller_id)
    ).one_or_none()
    if row is None:
        raise NotFound("order_not_found", "That order was not found.")
    user_id, guest_phone, confirmed, phone = row
    # Of an account never the number that was typed for the delivery: it may be somebody else's.
    own = phone if user_id is not None else guest_phone
    number_hash = number.number_ref(own) if own else confirmed
    if user_id is None and number_hash is None:
        raise NotFound("buyer_forgotten", f"{BRAND} does not know any more who ordered this.")
    return user_id, number_hash


def _holds(row: BuyerRefusal, now: datetime) -> bool:
    return row.user_id is not None or row.created_at > now - refusals.A_NUMBER_COUNTS


def _still_holds(now: datetime) -> ColumnElement[bool]:
    """A number alone, whose time is over, is refused no longer."""
    return or_(
        BuyerRefusal.user_id.is_not(None), BuyerRefusal.created_at > now - refusals.A_NUMBER_COUNTS
    )


def refuse(
    db: Session, actor: Actor, seller: Seller, *, seller_order_id: uuid.UUID | None,
    question_id: uuid.UUID | None,
) -> BuyerRefusal:  # fmt: skip
    """Take no more orders and questions from whoever placed this order, or asked this. Twice is once."""
    db.execute(select(Seller.id).where(Seller.id == seller.id).with_for_update(key_share=True))
    if seller_order_id is not None:
        user_id, phone_hash = _who_ordered(db, seller.id, seller_order_id)
    else:
        asked = db.execute(
            select(ProductQuestion.asker_user_id).where(
                ProductQuestion.id == question_id, ProductQuestion.seller_id == seller.id
            )
        ).one_or_none()
        if asked is None:
            raise NotFound("question_not_found", "That question was not found.")
        user_id = asked.asker_user_id
        if user_id is None:
            raise NotFound("buyer_forgotten", f"{BRAND} does not know any more who asked this.")
        # The account alone: the shop could type the numbers that it knows, one after the other, and would see
        # with which of them nothing can be ordered any more; so it would learn who asked (D-172).
        phone_hash = None
    # Of this order or this question alone: that another one is of the same person the shop must not learn
    # from it (D-172).
    standing = db.scalar(
        select(BuyerRefusal).where(
            BuyerRefusal.seller_id == seller.id, BuyerRefusal.ended_at.is_(None),
            BuyerRefusal.seller_order_id == seller_order_id if seller_order_id is not None
            else BuyerRefusal.question_id == question_id,
        )
    )  # fmt: skip
    if standing is not None and _holds(standing, _now()):
        return standing
    if standing is not None:
        # A number whose time is over, and the same order again: a new one, from today.
        standing.ended_at = _now()
        db.flush()
    row = BuyerRefusal(
        seller_id=seller.id, user_id=user_id, phone_hash=phone_hash, seller_order_id=seller_order_id,
        question_id=question_id, created_by_user_id=actor.user_id,
    )  # fmt: skip
    db.add(row)
    db.flush()
    record_by(
        db, actor, "seller.buyer_refused", "seller", seller.id,
        after={"refusal_id": str(row.id), "by": "order" if seller_order_id else "question"},
    )  # fmt: skip
    return row


def take_back(db: Session, actor: Actor, seller: Seller, refusal_id: uuid.UUID) -> None:
    row = db.scalar(
        select(BuyerRefusal)
        .where(BuyerRefusal.id == refusal_id, BuyerRefusal.seller_id == seller.id)
        .with_for_update()
    )
    if row is None:
        raise NotFound("refusal_not_found", "That was not found.")
    if row.ended_at is not None:
        return
    row.ended_at, row.ended_by_user_id = _now(), actor.user_id
    record_by(
        db,
        actor,
        "seller.buyer_taken_again",
        "seller",
        seller.id,
        after={"refusal_id": str(row.id)},
    )


def _name_on(order: Order | None, part: SellerOrder | None) -> str | None:
    """The name on an order, while the shop may see it: after it accepted, and not once the order ended
    undelivered (blueprint C.5). Else the order's code says enough."""
    if order is None or part is None:
        return None
    if not contact_visible(part.status, part.confirmed_at is not None):
        return None
    name = (order.address_snapshot or {}).get("recipient_name")
    return str(name) if name else None


def whom(
    db: Session,
    seller_id: uuid.UUID,
    *,
    seller_order_id: uuid.UUID | None,
    question_id: uuid.UUID | None,
) -> dict[str, Any]:
    """Whoever placed this order, or asked this question, as the shop knows them; and whether it has said no
    by this very order or question. That somebody is refused by another one it does not say: a shop never
    learns who asked (D-172)."""
    order = part = question = None
    if seller_order_id is not None:
        known = any(_who_ordered(db, seller_id, seller_order_id))
        part = db.get_one(SellerOrder, seller_order_id)
        order = db.get_one(Order, part.order_id)
        this: Any = BuyerRefusal.seller_order_id == seller_order_id
    else:
        question = db.scalar(
            select(ProductQuestion).where(
                ProductQuestion.id == question_id, ProductQuestion.seller_id == seller_id
            )
        )
        if question is None:
            raise NotFound("question_not_found", "That question was not found.")
        known = question.asker_user_id is not None
        this = BuyerRefusal.question_id == question_id
    return {
        "order_code": order.code if order is not None else None,
        "name": _name_on(order, part),
        "question": question.body if question is not None else None,
        "known": known,
        "refused": bool(
            db.scalar(
                select(BuyerRefusal.id).where(
                    BuyerRefusal.seller_id == seller_id, BuyerRefusal.ended_at.is_(None), this,
                    _still_holds(_now()),
                )
            )
        ),
    }  # fmt: skip


def of_shop(db: Session, seller_id: uuid.UUID) -> list[dict[str, Any]]:
    """From whom the shop takes nothing now: by what it knows them, an order or a question."""
    rows = db.execute(
        select(BuyerRefusal, Order, SellerOrder, ProductQuestion.body)
        .outerjoin(SellerOrder, SellerOrder.id == BuyerRefusal.seller_order_id)
        .outerjoin(Order, Order.id == SellerOrder.order_id)
        .outerjoin(ProductQuestion, ProductQuestion.id == BuyerRefusal.question_id)
        .where(
            BuyerRefusal.seller_id == seller_id,
            BuyerRefusal.ended_at.is_(None),
            _still_holds(_now()),
        )
        .order_by(BuyerRefusal.created_at.desc(), BuyerRefusal.id)
        .limit(500)
    ).all()
    return [
        {
            "id": row.id,
            "seller_order_id": row.seller_order_id,
            "order_code": order.code if order is not None else None,
            "name": _name_on(order, part),
            "question": asked,
            "refused_at": row.created_at,
            # Of somebody without an account it is the number, and that changes hands one day.
            "until": None if row.user_id is not None else row.created_at + refusals.A_NUMBER_COUNTS,
        }
        for row, order, part, asked in rows
    ]


def say_from_when(db: Session, actor: Actor, seller: Seller, santim: int | None) -> None:
    """From which sum on only orders with a confirmed number come; 0: every order; None: none."""
    if santim is not None and not number.available():
        raise Conflict(
            "numbers_not_confirmed_now", f"{BRAND} cannot confirm phone numbers at the moment."
        )
    before = seller.confirmed_number_from_santim
    if before == santim:
        return
    seller.confirmed_number_from_santim = santim
    record_by(
        db, actor, "seller.confirmed_numbers", "seller", seller.id,
        before={"from_santim": before}, after={"from_santim": santim},
    )  # fmt: skip


# -- staff --------------------------------------------------------------------------------------


def for_staff(db: Session, now: datetime) -> dict[str, Any]:
    """A buyer whom several shops shut out, and a shop that shuts out many (D-216). Nothing follows from it
    by itself: staff look at it, and talk to them."""
    by_shops = settings_store.get_int(db, "risk.refused_by_shops_to_look_at")
    of_buyers = settings_store.get_int(db, "risk.buyers_refused_to_look_at")
    since = now - LATELY
    rows = db.execute(
        select(
            BuyerRefusal.seller_id, BuyerRefusal.user_id, BuyerRefusal.phone_hash,
            BuyerRefusal.created_at, BuyerRefusal.ended_at, Store.slug, Store.name, Order.code,
            Order.guest_phone, User.phone,
        )
        .join(Store, Store.seller_id == BuyerRefusal.seller_id)
        .outerjoin(SellerOrder, SellerOrder.id == BuyerRefusal.seller_order_id)
        .outerjoin(Order, Order.id == SellerOrder.order_id)
        .outerjoin(User, User.id == BuyerRefusal.user_id)
        .where(or_(BuyerRefusal.ended_at.is_(None), BuyerRefusal.created_at > since))
        .order_by(BuyerRefusal.created_at.desc())
    ).all()  # fmt: skip
    # Somebody ordered once without an account, and then with one: by the number it is the same person.
    # While the number is that account's: one day the phone company gives it to somebody else.
    accounts = {
        row.phone_hash: row.user_id
        for row in rows
        if row.user_id and row.phone and number.number_ref(row.phone) == row.phone_hash
    }

    def who(row: Any) -> Any:
        return row.user_id or accounts.get(row.phone_hash, row.phone_hash)

    buyers: dict[Any, dict[str, Any]] = {}
    shut_out: dict[str, dict[str, Any]] = {}
    for row in rows:
        if row.created_at > since:
            shop = shut_out.setdefault(
                row.slug,
                {
                    "store_slug": row.slug,
                    "store_name": row.name,
                    "seller_id": row.seller_id,
                    "of": set(),
                },
            )
            shop["of"].add(who(row))
        alone = row.user_id is None and row.created_at <= now - refusals.A_NUMBER_COUNTS
        if row.ended_at is not None or alone:
            continue
        one = buyers.setdefault(
            who(row), {"shops": {}, "orders": [], "phone": None, "last_at": row.created_at}
        )
        one["shops"].setdefault(row.slug, {"store_slug": row.slug, "store_name": row.name})
        if row.code is not None:
            one["orders"].append(row.code)
        known = row.phone or row.guest_phone
        one["phone"] = one["phone"] or (mask_phone(known) if known else None)
    several = [
        one | {"shops": list(one["shops"].values())}
        for one in buyers.values() if len(one["shops"]) >= by_shops
    ]  # fmt: skip
    many = sorted(
        (one for one in shut_out.values() if len(one["of"]) >= of_buyers),
        key=lambda one: (-len(one["of"]), one["store_slug"]),
    )
    return {
        "by_shops": by_shops,
        "of_buyers": of_buyers,
        "days": LATELY.days,
        "buyers": several[:100],
        "shops": [
            {key: one[key] for key in ("store_slug", "store_name", "seller_id")}
            | {"buyers": len(one["of"])}
            for one in many[:100]
        ],
    }
