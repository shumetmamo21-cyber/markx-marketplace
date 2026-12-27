"""D-172: a buyer asks a shop before buying, through MarkX. Every test here fails before D-172."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffMember
from markx.core import settings_store
from markx.notifications import texts
from markx.notifications.models import EmailPurpose, Notification, NotificationDelivery
from markx.notifications.push import read_dev_push_outbox
from markx.offers import reminders
from markx.ops import retention
from markx.questions import service as questions
from markx.questions.models import ProductQuestion
from markx.sellers.models import Seller, SellerMember
from markx.worker import outbox
from markx.worker.runner import run_once
from tests import telegram_play as tg
from tests.api.test_d166_news_reach_whoever_has_no_telegram import _set
from tests.bazaar import A_PHONE, Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, checkout, make_seller
from tests.standins.smtp import SmtpStandIn

WORDS = "Is the box still closed?"
OWNER_TG, BUYER_TG = 727_000_001, 727_000_002


@pytest.fixture
def bazaar(db: DbSession, telegram_linking: Any) -> Bazaar:
    made = Bazaar(db, stock=60)
    outbox.drain(limit=None)
    return made


def _path(bazaar: Bazaar) -> str:
    return f"/catalog/products/{bazaar.product['slug']}/questions"


def _ask(bazaar: Bazaar, buyer: ApiClient, words: str = WORDS, **more: Any) -> Any:
    body = {"store_slug": "alpha", "question": words, "idempotency_key": uuid.uuid4().hex, **more}
    return buyer.post(_path(bazaar), json=body)


def _asked(bazaar: Bazaar, buyer: ApiClient, words: str = WORDS, **more: Any) -> str:
    made = _ask(bazaar, buyer, words, **more)
    assert made.status_code == 201, made.text
    return str(made.json()[0]["id"])


def _answer(bazaar: Bazaar, question: str, words: str = "Yes, and sealed.") -> Any:
    return bazaar.a.post(
        f"/seller/{bazaar.a_id}/questions/{question}/answer", json={"answer": words}
    )


def _standing(bazaar: Bazaar) -> list[dict[str, Any]]:
    return list(ApiClient().get(_path(bazaar)).json())


def _older(db: DbSession, question: str, **ago: float) -> None:
    db.execute(
        update(ProductQuestion)
        .where(ProductQuestion.id == uuid.UUID(question))
        .values(created_at=datetime.now(UTC) - timedelta(**ago))
    )
    db.commit()


# -- 1, 3: asked and answered ---------------------------------------------------------------------


def test_a_question_and_its_answer_stand_on_the_products_page(bazaar: Bazaar) -> None:
    assert _ask(bazaar, ApiClient()).status_code == 401
    buyer, _ = bazaar.buyer("0911555001")
    question = _asked(bazaar, buyer)
    assert _standing(bazaar) == []  # not before it is answered
    # The shop sees the words and the product, and nothing of who asks.
    page = bazaar.a.get(f"/seller/{bazaar.a_id}/questions", params={"lang": "en"})
    (waits,) = page.json()["waiting"]
    assert (waits["question"], waits["product_name"]) == (WORDS, "Samsung Galaxy A16")
    for never in ("0911555001", "911555001", "asker", "user"):
        assert never not in page.text, never
    assert bazaar.b.get(f"/seller/{bazaar.b_id}/questions").json()["waiting"] == []
    other = bazaar.b.post(
        f"/seller/{bazaar.b_id}/questions/{question}/answer", json={"answer": "Buy mine."}
    )
    assert error_code(other) == "question_not_found"

    assert _answer(bazaar, question).status_code == 200
    (stands,) = _standing(bazaar)
    assert (stands["question"], stands["answer"]) == (WORDS, "Yes, and sealed.")
    assert (stands["store_name"], set(stands)) == ("Alpha", {
        "id", "question", "answer", "asked_at", "answered_at", "store_name", "store_slug",
    })  # fmt: skip
    # The shop may correct it; the buyer is told once.
    assert _answer(bazaar, question, "Yes. Sealed, and with a charger.").status_code == 200
    assert _standing(bazaar)[0]["answer"] == "Yes. Sealed, and with a charger."


def test_only_for_me_stands_on_no_page_for_others(bazaar: Bazaar) -> None:
    buyer, _ = bazaar.buyer()
    question = _asked(bazaar, buyer, only_for_me=True)
    assert _answer(bazaar, question).status_code == 200
    assert _standing(bazaar) == []
    path = f"/me/questions?product={bazaar.product['slug']}"
    (mine,) = buyer.get(path).json()
    assert (mine["answer"], mine["only_for_me"]) == ("Yes, and sealed.", True)
    another, _ = bazaar.buyer()
    assert another.get(path).json() == []
    assert ApiClient().get(path).status_code == 401


def test_the_same_question_sent_again_is_one(bazaar: Bazaar, db: DbSession) -> None:
    buyer, _ = bazaar.buyer()
    for _ in range(2):
        assert _ask(bazaar, buyer, idempotency_key="the-same-key").status_code == 201
    assert len(db.scalars(select(ProductQuestion)).all()) == 1


# -- 4: what is not taken ---------------------------------------------------------------------------


def test_what_leads_elsewhere_and_what_is_never_sold_is_not_taken(bazaar: Bazaar) -> None:
    buyer, _ = bazaar.buyer()
    for words, code in (
        ("Call me: 0911 22 33 44", "question_leads_elsewhere"),
        ("Is it the one on myshop.com?", "question_leads_elsewhere"),
        ("x" * 301, "validation_failed"), ("   ", "validation_failed"),
    ):  # fmt: skip
        assert error_code(_ask(bazaar, buyer, words)) == code, words
    term = {"term": "whisky", "reason": "alcohol"}
    assert bazaar.staff.post("/admin/catalog/restricted-terms", json=term).status_code == 201
    assert error_code(_ask(bazaar, buyer, "Do you have whisky too?")) == "restricted_goods"
    question = _asked(bazaar, buyer)
    for words, code in (
        ("Write to @alpha_shop", "question_leads_elsewhere"),
        ("Yes, and whisky", "restricted_goods"),
    ):
        assert error_code(_answer(bazaar, question, words)) == code
    assert _standing(bazaar) == []


# -- 5: limits, and one's own shop ------------------------------------------------------------------


def test_limits_and_ones_own_shop(bazaar: Bazaar, db: DbSession) -> None:
    assert error_code(_ask(bazaar, bazaar.a)) == "own_store_question"
    buyer, _ = bazaar.buyer()
    first = _asked(bazaar, buyer)
    # One at a time to one shop about one product; another shop may be asked.
    assert error_code(_ask(bazaar, buyer, "And the colour?")) == "question_waits"
    _asked(bazaar, buyer, store_slug="beta")
    assert _answer(bazaar, first).status_code == 200
    third = _asked(bazaar, buyer, "And the colour?")
    assert _answer(bazaar, third).status_code == 200
    refused = _ask(bazaar, buyer, "And the weight?")
    assert (refused.status_code, error_code(refused)) == (429, "question_limit_product")
    settings_store.set_setting(db, "questions.per_product_a_day", 20)
    settings_store.set_setting(db, "questions.per_person_a_day", 3)
    db.commit()
    assert error_code(_ask(bazaar, buyer, "And the weight?")) == "question_limit_person"
    settings_store.set_setting(db, "questions.per_person_a_day", 100)
    settings_store.set_setting(db, "questions.per_shop_a_day", 2)
    db.commit()
    another, _ = bazaar.buyer()
    assert error_code(_ask(bazaar, another)) == "question_limit_shop"
    # A shop that does not sell it is not asked.
    make_seller(bazaar.staff, "0911000003", tin="0000000003", trade_name="Gamma")
    assert error_code(_ask(bazaar, another, store_slug="gamma")) == "question_shop_not_found"


# -- 2, 3: how both hear of it ----------------------------------------------------------------------


def test_the_shop_answers_by_replying_in_telegram(bazaar: Bazaar, db: DbSession) -> None:
    _set(db, A_PHONE, telegram_id=OWNER_TG)
    buyer, _ = bazaar.buyer("0911555002")
    _set(db, "0911555002", telegram_id=BUYER_TG)
    question = _asked(bazaar, buyer)
    run_once(datetime.now(UTC), outbox_limit=None)
    (said,) = [m for m in read_dev_push_outbox() if m["template"] == "question.asked_for_seller"]
    assert said["telegram_id"] == OWNER_TG
    words = texts.render_telegram(said["template"], said["params"], "en")
    for part in ("Alpha", WORDS, "reply to this message"):
        assert part in words, part
    assert "911555002" not in str(said)
    # The message that Telegram knows, by its number.
    sent = select(NotificationDelivery).where(
        NotificationDelivery.template == "question.asked_for_seller",
        NotificationDelivery.channel == "telegram",
    )
    db.expire_all()
    delivery = db.scalars(sent).one()
    delivery.provider_message_id = "4711"
    db.commit()

    def reply(words: str, to: int = 4711, who: int = OWNER_TG) -> Any:
        return tg.webhook(tg._envelope(who, text=words, reply_to_message={"message_id": to}))

    refused = tg._envelope(
        OWNER_TG, text="Call 0911 22 33 44", reply_to_message={"message_id": 4711}
    )
    # Telegram sends an update again when the answer was lost: it says the same again.
    assert "phone number" in tg.webhook(refused)["text"]
    assert "phone number" in tg.webhook(refused)["text"]
    # Somebody who answers by voice, or with a photo, must not believe that it went out.
    voice = tg._envelope(OWNER_TG, voice={"file_id": "x"}, reply_to_message={"message_id": 4711})
    assert "answer in words" in tg.webhook(voice)["text"]
    voice = tg._envelope(OWNER_TG, voice={"file_id": "x"}, reply_to_message={"message_id": 4712})
    assert tg.webhook(voice) == {"ok": True}
    assert _standing(bazaar) == []
    assert reply("Yes, sealed", to=4712) == {"ok": True}  # another message
    assert reply("Yes, sealed", who=BUYER_TG) == {"ok": True}  # another person's
    assert "went to the buyer" in reply("Yes, sealed")["text"]
    assert _standing(bazaar)[0]["answer"] == "Yes, sealed"
    assert "already has an answer" in reply("No, open")["text"]
    # The buyer hears of it in the same way, and once.
    for _ in range(2):
        run_once(datetime.now(UTC), outbox_limit=None)
    (heard,) = [m for m in read_dev_push_outbox() if m["template"] == "question.answered"]
    assert heard["telegram_id"] == BUYER_TG
    assert "Yes, sealed" in texts.render_telegram(heard["template"], heard["params"], "am")
    link = heard["reply_markup"]["inline_keyboard"][0][0]
    assert f"/p/{bazaar.product['slug']}#questions" in str(link)
    assert question


@pytest.mark.usefixtures("email_on")
def test_both_hear_by_email_without_telegram_after_the_news_of_orders(
    bazaar: Bazaar, db: DbSession, mail_server: SmtpStandIn
) -> None:
    _set(db, A_PHONE, "shop@example.com")
    buyer, _ = bazaar.buyer("0911555003")
    _set(db, "0911555003", "buyer@example.com")
    question = _asked(bazaar, buyer, "Is it <b>new</b>?")
    for _ in range(2):
        run_once(datetime.now(UTC), outbox_limit=None)
    (mail,) = mail_server.taken
    assert str(mail.message["To"]) == "shop@example.com"
    assert f"/seller/{bazaar.a_id}/questions" in mail.part("html")
    assert "&lt;b&gt;new&lt;/b&gt;" in mail.part("html")
    assert "buyer@example.com" not in mail.part("html") + mail.part("plain")
    assert _answer(bazaar, question).status_code == 200
    for _ in range(2):
        run_once(datetime.now(UTC), outbox_limit=None)
    assert str(mail_server.taken[-1].message["To"]) == "buyer@example.com"
    assert "Yes, and sealed." in mail_server.taken[-1].part("plain")
    # Once a third of what is there for news of orders is used, no email about a question goes out,
    # and those about orders still do.
    from markx.notifications import email

    room = email.parts(db).orders
    for _ in range(int(room * 0.3) - 2):
        email.reserve(
            db, purpose=EmailPurpose.ORDER, address="x@example.com", user_id=None,
            now=datetime.now(UTC),
        )  # fmt: skip
    db.commit()
    assert not email.has_room(db, EmailPurpose.ORDER, datetime.now(UTC), last=True)
    assert email.has_room(db, EmailPurpose.ORDER, datetime.now(UTC))
    another, _ = bazaar.buyer()
    _asked(bazaar, another)
    before = len(mail_server.taken)
    for _ in range(2):
        run_once(datetime.now(UTC), outbox_limit=None)
    assert len(mail_server.taken) == before


# -- 4: staff ---------------------------------------------------------------------------------------


def test_reported_and_taken_down(bazaar: Bazaar, db: DbSession) -> None:
    buyer, _ = bazaar.buyer("0911555004")
    question = _asked(bazaar, buyer)
    assert _answer(bazaar, question).status_code == 200
    report = {"target_type": "question", "target_id": question, "reason": "offensive"}
    assert ApiClient().post("/reports", json=report).status_code == 201
    (flag,) = bazaar.staff.get("/admin/reports", params={"target_type": "question"}).json()
    assert (flag["product_slug"], flag["store_slug"]) == (bazaar.product["slug"], "alpha")
    assert WORDS in flag["excerpt"]
    listed = bazaar.staff.get("/admin/questions", params={"which": "answered"})
    assert [one["id"] for one in listed.json()] == [question]
    assert "0911555004" not in listed.text
    path = f"/admin/questions/{question}"
    assert bazaar.a.post(f"{path}/take-down", json={"reason": "Rude."}).status_code in (401, 403)
    assert bazaar.staff.post(f"{path}/take-down", json={"reason": "Rude."}).status_code == 200
    assert _standing(bazaar) == []
    assert bazaar.a.get(f"/seller/{bazaar.a_id}/questions").json()["answered"] == []
    assert error_code(_answer(bazaar, question, "Again")) == "question_not_found"
    mine = buyer.get(f"/me/questions?product={bazaar.product['slug']}").json()
    assert (mine[0]["taken_down"], mine[0]["answer"]) == (True, None)
    assert error_code(ApiClient().post("/reports", json=report)) == "report_target_not_found"
    assert bazaar.staff.post(f"{path}/put-back").status_code == 200
    assert len(_standing(bazaar)) == 1
    done = db.scalars(text("select action from audit_log where action like 'question.%'")).all()  # type: ignore[call-overload]
    assert sorted(done) == ["question.answer", "question.put_back", "question.take_down"]


# -- 6: a question that waits ----------------------------------------------------------------------


def test_a_question_that_waits_too_long(bazaar: Bazaar, db: DbSession) -> None:
    buyer, _ = bazaar.buyer()
    question = _asked(bazaar, buyer)
    noon = datetime.now(UTC).replace(hour=9, minute=0)
    now = max(noon, datetime.now(UTC)) if reminders.may_send(datetime.now(UTC)) else noon
    _older(db, question, hours=23)
    assert bazaar.staff.get("/admin/offers/shops-to-call").json()["shops"] == []
    _older(db, question, hours=26)
    if now < datetime.now(UTC) - timedelta(hours=2):
        now += timedelta(days=1)
    (shop,) = bazaar.staff.get("/admin/offers/shops-to-call").json()["shops"]
    assert (shop["store_name"], shop["questions"]) == ("Alpha", 1)
    today = {one["key"]: one["count"] for one in bazaar.staff.get("/admin/today").json()["waiting"]}
    assert today["shops_to_call"] == 1
    # The buyer is told once, with the shops that have it now.
    assert questions.tell_who_waits(db, now.replace(hour=23)) == 0  # nobody is woken
    assert questions.tell_who_waits(db, now) == 1
    assert questions.tell_who_waits(db, now) == 0
    db.commit()
    (told,) = db.scalars(select(Notification).where(Notification.template == "question.waits"))
    assert told.params["count"] == 1  # Beta
    # The days on which the shop is away do not count, nor those before it came back.
    db.execute(
        update(Seller)
        .where(Seller.id == bazaar.a_id)
        .values(away_since=now, back_on=now.date() + timedelta(days=5), away_by="shop")
    )
    db.commit()
    assert bazaar.staff.get("/admin/offers/shops-to-call").json()["shops"] == []
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/back").status_code == 200
    assert bazaar.staff.get("/admin/offers/shops-to-call").json()["shops"] == []
    # An answer ends it.
    db.execute(update(Seller).values(returned_at=None))
    db.commit()
    assert len(bazaar.staff.get("/admin/offers/shops-to-call").json()["shops"]) == 1
    assert _answer(bazaar, question).status_code == 200
    assert bazaar.staff.get("/admin/offers/shops-to-call").json()["shops"] == []


# -- 7: who asked is forgotten ---------------------------------------------------------------------


def test_who_asked_is_forgotten_and_the_words_stay(bazaar: Bazaar, db: DbSession) -> None:
    buyer, _ = bazaar.buyer()
    old, young = _asked(bazaar, buyer), None
    assert _answer(bazaar, old).status_code == 200
    young = _asked(bazaar, buyer, "And the colour?")
    _older(db, old, days=91)
    _older(db, young, days=89)
    retention.prune(db, datetime.now(UTC))
    db.commit()
    db.expire_all()
    known = dict(db.execute(select(ProductQuestion.id, ProductQuestion.asker_user_id)).all())
    assert known[uuid.UUID(old)] is None
    assert known[uuid.UUID(young)] is not None
    assert _standing(bazaar)[0]["question"] == WORDS
    told = db.scalars(
        select(Notification.params).where(Notification.template == "question.answered")
    ).all()
    assert told == []
    # An answer to a question whose asker is forgotten goes to nobody.
    _older(db, young, days=91)
    retention.prune(db, datetime.now(UTC))
    db.commit()
    assert _answer(bazaar, young, "Black").status_code == 200
    assert len(_standing(bazaar)) == 2


# -- what the review of D-172 found ----------------------------------------------------------------


def test_nothing_that_is_left_says_who_asked(bazaar: Bazaar, db: DbSession) -> None:
    buyer, _ = bazaar.buyer()
    question = _asked(bazaar, buyer, only_for_me=True)
    assert _answer(bazaar, question).status_code == 200
    report = {"target_type": "question", "target_id": question, "reason": "offensive"}
    filed = buyer.post("/reports", json=report)
    assert filed.status_code == 201
    done = {"outcome": "dismissed", "note": "It is polite."}
    assert bazaar.staff.post(f"/admin/reports/{filed.json()['id']}/resolve", json=done).status_code == 200  # fmt: skip
    asker = db.scalars(select(ProductQuestion.asker_user_id)).one()
    assert db.scalar(select(func.count()).where(Notification.user_id == asker)) == 2
    _older(db, question, days=91)
    retention.prune(db, datetime.now(UTC))
    db.commit()
    for table in ("product_questions", "reports", "notifications", "audit_log"):
        rows = db.execute(text(f"select to_jsonb({table}) from {table}")).scalars()
        assert not [row for row in rows if question in str(row) and str(asker) in str(row)], table
    assert db.scalar(select(func.count()).where(Notification.user_id == asker)) == 0


def test_staff_do_not_decide_about_their_own_question_and_the_audit_does_not_say_so(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, _ = bazaar.buyer()
    question = _asked(bazaar, buyer)
    db.execute(update(ProductQuestion).values(asker_user_id=select(StaffMember.user_id).limit(1).scalar_subquery()))  # fmt: skip
    db.commit()
    down = bazaar.staff.post(f"/admin/questions/{question}/take-down", json={"reason": "Mine."})
    assert error_code(down) == "conflict_own_submission"
    assert db.execute(text("select count(*) from audit_log where target_id = :id"), {"id": question}).scalar() == 0  # fmt: skip


def test_a_suspended_shop_answers_nobody(bazaar: Bazaar, db: DbSession) -> None:
    buyer, _ = bazaar.buyer()
    question = _asked(bazaar, buyer)
    reason = {"reason": "A test of what a suspended shop may do."}
    suspended = bazaar.staff.post(f"/admin/sellers/{bazaar.a_id}/suspend", json=reason)
    assert suspended.status_code == 200, suspended.text
    assert _answer(bazaar, question, "Come and pay me first.").status_code in (403, 409)
    assert db.scalar(select(func.count()).where(Notification.template == "question.answered")) == 0


@pytest.mark.usefixtures("email_on")
def test_emails_about_questions_leave_a_buyers_orders_alone(
    bazaar: Bazaar, db: DbSession, mail_server: SmtpStandIn
) -> None:
    for key in ("questions.per_person_a_day", "questions.per_product_a_day"):
        settings_store.set_setting(db, key, 20)
    db.commit()
    buyer, address = bazaar.buyer("0911555005")
    _set(db, "0911555005", "buyer@example.com")
    for number in range(16):
        assert _answer(bazaar, _asked(bazaar, buyer, f"Number {number}?")).status_code == 200
        for _ in range(2):
            run_once(datetime.now(UTC), outbox_limit=None)
    mine = [one for one in mail_server.taken if one.recipient == "buyer@example.com"]
    assert len(mine) == 10
    add_to_cart(buyer, bazaar.a128["id"])
    assert checkout(buyer, address, {"alpha": "seller_rider"}).status_code == 201
    for _ in range(2):
        run_once(datetime.now(UTC), outbox_limit=None)
    mine = [one for one in mail_server.taken if one.recipient == "buyer@example.com"]
    assert len(mine) == 11


def test_whoever_has_left_the_shop_answers_no_more_in_the_bot(
    bazaar: Bazaar, db: DbSession
) -> None:
    _set(db, A_PHONE, telegram_id=OWNER_TG)
    buyer, _ = bazaar.buyer()
    _asked(bazaar, buyer)
    run_once(datetime.now(UTC), outbox_limit=None)
    db.execute(
        update(NotificationDelivery)
        .where(NotificationDelivery.template == "question.asked_for_seller")
        .values(provider_message_id="4711")
    )
    db.execute(
        update(SellerMember).where(SellerMember.seller_id == bazaar.a_id).values(is_active=False)
    )
    db.commit()
    reply = tg._envelope(OWNER_TG, text="Yes", reply_to_message={"message_id": 4711})
    assert "do not answer for this shop" in tg.webhook(reply)["text"]
    assert db.scalars(select(ProductQuestion.answer)).one() is None
