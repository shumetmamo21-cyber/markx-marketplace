"""The routes by which shop and buyer settle a problem (D-176). The buyer's are there twice: for
whoever is signed in, and for a guest by the order's own link. Reporting with an account, writing and
deciding are in `orders.router`; the photos in `images.router`.

`/me/orders/{o}/seller-orders/{p}/problem/answer|done`           the buyer's yes or no
`/track/{o}/seller-orders/{p}/problem[/messages|/answer|/done]`  a guest reports, writes, says yes or no
`/seller/{s}/orders/{p}/problem/answer|done|goods-good`          the shop answers and does it
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response

from markx.core.http import Db
from markx.orders import aftercare, selectors, service, settling
from markx.orders.models import Order, SellerOrder
from markx.orders.router import Buyer, LangQuery, OrderHandler, _seller_order_out
from markx.orders.schemas import (
    GoodsGoodIn,
    OrderOut,
    ProblemAnswerIn,
    ProblemDoneIn,
    ProblemIn,
    ProblemMessageIn,
    SellerOrderOut,
    ShopAnswerIn,
    ShopDoneIn,
)
from markx.trust.models import Way

router = APIRouter(tags=["orders"])
seller_router = APIRouter(prefix="/seller/{seller_id}", tags=["seller: orders"])
Expires = Annotated[int, Query(ge=0)]
Signature = Annotated[str, Query(min_length=20, max_length=64)]


@router.post(
    "/me/orders/{order_id}/seller-orders/{seller_order_id}/problem/answer", response_model=OrderOut
)
def answer_the_shops_offer(
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    body: ProblemAnswerIn,
    buyer: Buyer,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """Yes: shop and buyer have agreed. No: MarkX's staff decide."""
    order, part = aftercare.buyers_part(db, buyer.user, order_id, seller_order_id)
    settling.buyer_answers(
        db, order, part, user_id=buyer.user.id, yes=body.yes, offer_number=body.offer_number,
        words=body.words,
    )  # fmt: skip
    return OrderOut.model_validate(selectors.buyer_order(db, buyer.user.id, order_id, lang))


@router.post(
    "/me/orders/{order_id}/seller-orders/{seller_order_id}/problem/done", response_model=OrderOut
)
def say_whether_it_is_there(
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    body: ProblemDoneIn,
    buyer: Buyer,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """Whether the money, or the other piece, is there: a yes ends the problem."""
    order, part = aftercare.buyers_part(db, buyer.user, order_id, seller_order_id)
    settling.buyer_says_whether(db, order, part, user_id=buyer.user.id, yes=body.yes)
    return OrderOut.model_validate(selectors.buyer_order(db, buyer.user.id, order_id, lang))


# -- a guest, by the order's own link ---------------------------------------------------------------


def _by_link(
    db: Db, order_id: uuid.UUID, seller_order_id: uuid.UUID, expires: int, signature: str,
    response: Response, lang: str, act: Callable[[Order, SellerOrder], object],
) -> OrderOut:  # fmt: skip
    order, part = aftercare.guests_part(
        db, order_id, seller_order_id, expires=expires, signature=signature
    )
    act(order, part)
    response.headers["Cache-Control"] = "no-store"
    return OrderOut.model_validate(selectors.tracking_view(db, order, lang))


@router.post(
    "/track/{order_id}/seller-orders/{seller_order_id}/problem", response_model=OrderOut
)  # fmt: skip
def guest_reports_a_problem(
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    body: ProblemIn,
    expires: Expires,
    signature: Signature,
    response: Response,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    """ "Report a problem" on a guest's order, in the same time and words as with an account."""
    return _by_link(
        db, order_id, seller_order_id, expires, signature, response, lang,
        lambda order, part: settling.report(
            db, order, part, user_id=None, problem_type=body.problem_type,
            description=body.description, wish=body.wish, wrong=body.goods, sizes=body.sizes,
        ),
    )  # fmt: skip


@router.post(
    "/track/{order_id}/seller-orders/{seller_order_id}/problem/messages", response_model=OrderOut
)
def guest_adds_to_a_problem(
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    body: ProblemMessageIn,
    expires: Expires,
    signature: Signature,
    response: Response,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    return _by_link(
        db, order_id, seller_order_id, expires, signature, response, lang,
        lambda order, part: service.add_to_dispute(
            db, order, part, user_id=None, body=body.body, idempotency_key=body.idempotency_key
        ),
    )  # fmt: skip


@router.post(
    "/track/{order_id}/seller-orders/{seller_order_id}/problem/answer", response_model=OrderOut
)
def guest_answers_the_shops_offer(
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    body: ProblemAnswerIn,
    expires: Expires,
    signature: Signature,
    response: Response,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    return _by_link(
        db, order_id, seller_order_id, expires, signature, response, lang,
        lambda order, part: settling.buyer_answers(
            db, order, part, user_id=None, yes=body.yes, offer_number=body.offer_number,
            words=body.words,
        ),
    )  # fmt: skip


@router.post(
    "/track/{order_id}/seller-orders/{seller_order_id}/problem/done", response_model=OrderOut
)
def guest_says_whether_it_is_there(
    order_id: uuid.UUID,
    seller_order_id: uuid.UUID,
    body: ProblemDoneIn,
    expires: Expires,
    signature: Signature,
    response: Response,
    db: Db,
    lang: LangQuery = "am",
) -> OrderOut:
    return _by_link(
        db, order_id, seller_order_id, expires, signature, response, lang,
        lambda order, part: settling.buyer_says_whether(
            db, order, part, user_id=None, yes=body.yes
        ),
    )  # fmt: skip


# -- the shop --------------------------------------------------------------------------------------


@seller_router.post("/orders/{seller_order_id}/problem/answer", response_model=SellerOrderOut)
def shop_answers_a_problem(
    seller_order_id: uuid.UUID,
    body: ShopAnswerIn,
    context: OrderHandler,
    db: Db,
    lang: LangQuery = "am",
) -> SellerOrderOut:
    """Another piece, a part of the money, all of it, or "I do not agree". It can be changed until the
    buyer has answered."""
    settling.shop_answers(
        db, context.seller, context.member, seller_order_id, way=Way(body.way),
        amount_santim=body.amount_santim, goods_back=body.goods_back, reason=body.reason, sizes=body.sizes,
    )  # fmt: skip
    return _seller_order_out(db, context, seller_order_id, lang)


@seller_router.post("/orders/{seller_order_id}/problem/done", response_model=SellerOrderOut)
def shop_says_it_is_done(
    seller_order_id: uuid.UUID,
    body: ShopDoneIn,
    context: OrderHandler,
    db: Db,
    lang: LangQuery = "am",
) -> SellerOrderOut:
    """ "I have paid it back", or "the other piece is there": the buyer is asked."""
    settling.shop_says_done(
        db, context.seller, context.member, seller_order_id, keys=body.digital_keys
    )
    return _seller_order_out(db, context, seller_order_id, lang)


@seller_router.post("/orders/{seller_order_id}/problem/goods-good", response_model=SellerOrderOut)
def goods_that_came_back_are_good(
    seller_order_id: uuid.UUID,
    body: GoodsGoodIn,
    context: OrderHandler,
    request: Request,
    db: Db,
    lang: LangQuery = "am",
) -> SellerOrderOut:
    """The shop has looked at the goods that came back: those that are good are on sale again."""
    settling.goods_are_good(
        db, context.principal.actor(request), context.seller, context.member, seller_order_id,
        good=body.order_item_ids,
    )  # fmt: skip
    return _seller_order_out(db, context, seller_order_id, lang)
