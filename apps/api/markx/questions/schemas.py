from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import Field, StringConstraints

from markx.core.schemas import ApiModel
from markx.questions.models import MAX_ANSWER, MAX_QUESTION

Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION)]  # fmt: skip
Answer = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_ANSWER)]  # fmt: skip


class AskIn(ApiModel):
    """One question about this product to one shop that sells it (D-172)."""

    store_slug: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=60)
    question: Question
    # Its answer stands on no page for others.
    only_for_me: bool = False
    # Sent again with the same key, it is still one question.
    idempotency_key: str = Field(min_length=8, max_length=64)


class QuestionOut(ApiModel):
    """A question and its answer, without a name."""

    id: uuid.UUID
    question: str
    answer: str | None
    asked_at: datetime
    answered_at: datetime | None
    store_name: str
    store_slug: str


class MyQuestionOut(QuestionOut):
    only_for_me: bool
    # Staff took it down: it stands on no page.
    taken_down: bool


class ShopQuestionOut(ApiModel):
    """What the shop sees of a question: never who asked."""

    id: uuid.UUID
    question: str
    answer: str | None
    asked_at: datetime
    answered_at: datetime | None
    only_for_me: bool
    product_name: str
    product_slug: str


class ShopQuestionsOut(ApiModel):
    waiting: list[ShopQuestionOut]
    waiting_count: int
    answered: list[ShopQuestionOut]


class AnswerIn(ApiModel):
    answer: Answer


class StaffQuestionOut(QuestionOut):
    only_for_me: bool
    product_name: str
    product_slug: str
    taken_down_at: datetime | None
    taken_down_reason: str | None


class TakeDownIn(ApiModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]
