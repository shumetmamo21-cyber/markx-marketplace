"""Ask the shop before buying (D-172).

`/catalog/products/{slug}/questions`   anyone reads; whoever is signed in asks
`/me/questions`                        what this person asked about one product
`/seller/{seller_id}/questions`        whoever answers the shop's orders
`/admin/questions`                     staff who handle reviews and reports
"""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from markx.accounts.deps import Principal, SellerContext, require_seller, require_staff
from markx.accounts.permissions import SellerCapability, StaffCapability
from markx.audit.service import Actor
from markx.core.http import Db
from markx.core.paging import more
from markx.orders.router import Buyer
from markx.questions import service
from markx.questions.models import ProductQuestion
from markx.questions.schemas import (
    AnswerIn,
    AskIn,
    MyQuestionOut,
    QuestionOut,
    ShopQuestionsOut,
    StaffQuestionOut,
    TakeDownIn,
)

public_router = APIRouter(prefix="/catalog", tags=["catalog"])
buyer_router = APIRouter(tags=["questions"])
seller_router = APIRouter(prefix="/seller/{seller_id}", tags=["seller: questions"])
admin_router = APIRouter(prefix="/admin/questions", tags=["admin: questions"])

Answerer = Annotated[SellerContext, Depends(require_seller(SellerCapability.HANDLE_ORDERS))]
Moderator = Annotated[Principal, Depends(require_staff(StaffCapability.MODERATE_REVIEWS))]
Slug = Annotated[str, Path(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=120)]
LangQuery = Annotated[str, Query(pattern="^(am|en)$")]


@public_router.get("/products/{slug}/questions", response_model=list[QuestionOut])
def product_questions(
    slug: Slug, response: Response, db: Db, limit: Annotated[int, Query(ge=1, le=1000)] = 10
) -> list[QuestionOut]:
    """Questions about a product that a shop answered, the newest answer first, without a name.
    What is only for whoever asked is not among them."""
    response.headers["Cache-Control"] = "public, max-age=60"
    product = service.shown_product(db, slug)
    return [QuestionOut(**row) for row in service.standing(db, product, limit=limit)]


@buyer_router.get("/me/questions", response_model=list[MyQuestionOut])
def my_questions(
    principal: Buyer,
    db: Db,
    product: Annotated[str, Query(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=120)],
) -> list[MyQuestionOut]:
    """What this person asked about this product, the newest first, also what waits."""
    shown = service.shown_product(db, product)
    return [MyQuestionOut(**row) for row in service.mine(db, principal.user, shown)]


@public_router.post(
    "/products/{slug}/questions", response_model=list[MyQuestionOut], status_code=201
)
def ask_the_shop(slug: Slug, body: AskIn, principal: Buyer, db: Db) -> list[MyQuestionOut]:
    """Ask one shop that sells it. The shop never sees who asks. A phone number, a website or a
    name in a messenger is not taken (`question_leads_elsewhere`), nor what is never sold here
    (`restricted_goods`). Answers with everything this person asked about the product."""
    service.ask(
        db, principal.user, slug, store_slug=body.store_slug, words=body.question,
        only_for_me=body.only_for_me, idempotency_key=body.idempotency_key,
    )  # fmt: skip
    shown = service.shown_product(db, slug)
    return [MyQuestionOut(**row) for row in service.mine(db, principal.user, shown)]


@seller_router.get("/questions", response_model=ShopQuestionsOut)
def shop_questions(
    context: Answerer,
    db: Db,
    before: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    lang: LangQuery = "am",
    waiting: Annotated[int, more()] = service.WAITING_SHOWN,
) -> ShopQuestionsOut:
    """What waits for the shop's answer, the longest first, and what it has answered; page the
    latter with `before` = the last id. `waiting`: so many of the former."""
    return ShopQuestionsOut(
        **service.of_shop(
            db, context.seller.id, language=lang, before=before, limit=limit, shown=waiting
        )
    )


@seller_router.post("/questions/{question_id}/answer", response_model=ShopQuestionsOut)
def answer_question(
    question_id: uuid.UUID,
    body: AnswerIn,
    context: Answerer,
    request: Request,
    db: Db,
    lang: LangQuery = "am",
) -> ShopQuestionsOut:
    """Answer it, or correct the answer. The buyer is told of the first one."""
    service.answer(
        db, context.principal.actor(request), context.seller, question_id, words=body.answer,
        again=True,
    )  # fmt: skip
    return ShopQuestionsOut(
        **service.of_shop(
            db, context.seller.id, language=lang, before=None, limit=20, shown=service.WAITING_SHOWN
        )
    )


@admin_router.get("", response_model=list[StaffQuestionOut])
def questions_for_staff(
    _: Moderator,
    db: Db,
    which: Literal["waiting", "answered", "taken_down"] = "answered",
    before: uuid.UUID | None = None,
    question_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    lang: LangQuery = "am",
) -> list[StaffQuestionOut]:
    """The newest questions first; page with `before` = the last id. Or the one of `question_id`,
    wherever it stands. Never who asked."""
    return [
        StaffQuestionOut(**row)
        for row in service.for_staff(
            db, which=which, language=lang, before=before, limit=limit, only=question_id
        )
    ]


def _took(db: Db, actor: Actor, question_id: uuid.UUID, reason: str | None) -> StaffQuestionOut:
    question: ProductQuestion = service.take_down(db, actor, question_id, reason=reason)
    return StaffQuestionOut(**service.one_for_staff(db, question.id, language="am"))


@admin_router.post("/{question_id}/take-down", response_model=StaffQuestionOut)
def take_question_down(
    question_id: uuid.UUID, body: TakeDownIn, staff: Moderator, request: Request, db: Db
) -> StaffQuestionOut:
    """Question and answer go from every page; the reason is written down."""
    return _took(db, staff.actor(request), question_id, body.reason)


@admin_router.post("/{question_id}/put-back", response_model=StaffQuestionOut)
def put_question_back(
    question_id: uuid.UUID, staff: Moderator, request: Request, db: Db
) -> StaffQuestionOut:
    return _took(db, staff.actor(request), question_id, None)
