"""D-159: what the page of an application promises, Telegram says: what MarkX decided, in words
of its own, with a button to the shop's page. It fails on the code before D-159, where all
three were "You have a new message from MarkX", without a button."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole
from markx.core.brand import BRAND
from markx.notifications import texts
from markx.notifications.models import Notification
from markx.sellers import service
from markx.telegram_bot import keyboards
from tests.conftest import ApiClient
from tests.factories import approve_seller, staff_client, start_application, submit_application

STAFF, OWNER = "0911990590", "0911990591"


@pytest.fixture
def staff(db: DbSession) -> ApiClient:
    return staff_client(db, STAFF, StaffRole.OPERATIONS)


@pytest.mark.parametrize("decided", ["approved", "rejected", "documents_requested"])
def test_what_was_decided_about_an_application_is_told_with_a_button(
    staff: ApiClient, db: DbSession, decided: str
) -> None:
    owner, seller_id = start_application(staff, OWNER)
    submit_application(owner, seller_id)
    if decided == "approved":
        approve_seller(staff, seller_id)
        said = {"en": "your shop is approved", "am": "ጸድቋል"}
    elif decided == "rejected":
        reason = {"reason": f"A reason that stays on {BRAND}"}
        done = staff.post(f"/admin/sellers/{seller_id}/reject", json=reason)
        assert done.status_code == 200, done.text
        said = {"en": "was not approved", "am": "አልጸደቀም"}
    else:
        reason = {"reason": f"A reason that stays on {BRAND}"}
        done = staff.post(f"/admin/sellers/{seller_id}/request-documents", json=reason)
        assert done.status_code == 200, done.text
        said = {"en": "needs something more", "am": "ተጨማሪ ነገር ያስፈልጋል"}
    db.rollback()
    message = db.scalars(
        select(Notification)
        .where(Notification.channel == "in_app", Notification.template.like("seller.%"))
        .order_by(Notification.created_at.desc(), Notification.id.desc())
    ).first()
    assert message is not None
    for language, words in said.items():
        text = texts.render_telegram(message.template, message.params, language)
        assert words in text
        assert text != texts.GENERIC_TEXT[language]
        assert f"stays on {BRAND}" not in text
        markup = keyboards.for_notification(message.template, message.params, language)
        assert markup is not None
        [[press]] = markup["inline_keyboard"]
        assert press["url"] == f"http://testserver/{language}/seller/{seller_id}"


def test_no_decision_about_an_application_is_without_words() -> None:
    code = Path(service.__file__).read_text(encoding="utf-8")
    decided = set(re.findall(r'"(seller\.(?:application_\w+|documents_requested))"', code))
    assert decided == keyboards.APPLICATION_TEMPLATES
    assert decided <= set(texts.TELEGRAM_TEXTS)
