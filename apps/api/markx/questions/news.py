"""What messages about a question say, read when they go out (D-172)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.accounts.models import User
from markx.notifications import question_texts as texts
from markx.questions import service
from markx.questions.models import ProductQuestion
from markx.sellers.models import Store


def _question(db: Session, params: dict[str, Any]) -> ProductQuestion | None:
    try:
        question_id = uuid.UUID(str(params.get("question_id")))
    except ValueError:
        return None
    return db.get(ProductQuestion, question_id, populate_existing=True)


def still_true(db: Session, template: str, params: dict[str, Any]) -> bool:
    question = _question(db, params)
    if question is None or question.taken_down_at is not None:
        return False
    return (question.answered_at is not None) == (template == texts.ANSWERED)


def words(db: Session, template: str, params: dict[str, Any], user: User) -> dict[str, Any] | None:
    """Only while it is so, and an answer only for whoever asked."""
    question = _question(db, params)
    if question is None or not still_true(db, template, params):
        return None
    if template != texts.ASKED and question.asker_user_id != user.id:
        return None
    names = service.product_names(db, {question.product_id}, user.language)
    return {
        texts.SHOP: db.scalar(select(Store.name).where(Store.seller_id == question.seller_id)),
        texts.PRODUCT: names.get(question.product_id),
        texts.WORDS: question.body,
        texts.ANSWER: question.answer,
        texts.PRIVATE: question.only_for_me,
    }
