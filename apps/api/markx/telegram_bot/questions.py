"""A shop answers a question by replying to its message (D-172). Which question it is says the
message that somebody replied to; the rules are `questions/service.py`'s, and who may answer
`seller_membership`'s."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.accounts.models import User
from markx.accounts.permissions import SellerCapability
from markx.audit.service import Actor
from markx.core.errors import AppError
from markx.notifications.models import DeliveryChannel, Notification, NotificationDelivery
from markx.notifications.question_texts import ASKED
from markx.questions import service
from markx.questions.models import MAX_ANSWER
from markx.telegram_bot import keyboards as kb
from markx.telegram_bot.texts import error_text, say

Answer = tuple[str, dict[str, Any] | None]


def replied_to(db: Session, user: User, message_id: int) -> tuple[uuid.UUID, uuid.UUID] | None:
    """The shop and the question of the message that this person replied to, or None."""
    params = db.scalar(
        select(Notification.params)
        .join(NotificationDelivery, NotificationDelivery.notification_id == Notification.id)
        .where(
            Notification.user_id == user.id,
            Notification.template == ASKED,
            NotificationDelivery.channel == DeliveryChannel.TELEGRAM.value,
            NotificationDelivery.provider_message_id == str(message_id),
        )
        .order_by(NotificationDelivery.created_at.desc())
        .limit(1)
    )
    if not params:
        return None
    return uuid.UUID(str(params["seller_id"])), uuid.UUID(str(params["question_id"]))


def answered(
    db: Session, user: User, seller_id: uuid.UUID, question_id: uuid.UUID, words: str,
    language: str, *, replay: bool,
) -> Answer:  # fmt: skip
    from markx.accounts.deps import seller_membership

    page = kb.markup([[kb.questions_link(language, seller_id)]])
    if len(words) > MAX_ANSWER:
        return say("question_too_long", language, most=MAX_ANSWER), page
    try:
        _, seller = seller_membership(db, user.id, seller_id, SellerCapability.HANDLE_ORDERS)
        if not replay:
            with db.begin_nested():
                question = service.answer(
                    db, Actor(type="user", user_id=user.id), seller, question_id, words=words,
                    again=False,
                )  # fmt: skip
        else:
            found = service.question_of(db, question_id)
            if found is None:
                return error_text("question_not_found", language), page
            question = found[0]
            if question.answer is None:
                service.checked(db, words, "answer")  # refused before, and for the same reason now
                return error_text("question_not_found", language), page
    except AppError as refused:
        if refused.code in ("seller_not_found", "permission_denied"):
            # Whoever has left the shop's team.
            return say("question_not_yours", language), None
        return error_text(refused.code, language), page
    key = "question_answered_private" if question.only_for_me else "question_answered"
    return say(key, language), page
