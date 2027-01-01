"""What the last night left (D-145).

* While a shop is suspended its pictures are not in the public store: those of its
  listings, its own of shared products, and its logo. They come back with the shop.
* An owner who blocked the bot is warned about the prices by email instead.
* The message about prices in Telegram says which shop.
* After "not yet" staff can say "MarkX has it now", and who was told hears it once.

Every test here fails on the code before D-145, but for the four of
`test_nobody_else_gets_that_email`: they say what must go on not happening.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session as DbSession

from markx.backup.references import file_references
from markx.catalog.models import ProductImage, ProductRequest
from markx.core.brand import BRAND
from markx.core.config import get_config
from markx.core.storage import StorageUnavailable, get_private_storage, get_public_storage
from markx.images import copies
from markx.images import service as images
from markx.notifications import texts
from markx.notifications.models import Notification, Outbox
from markx.notifications.push import PushErrorCode, PushSendError, PushStatus, read_dev_push_outbox
from markx.search import requests
from markx.sellers.models import Seller, Store
from markx.worker.runner import run_once
from tests.api.test_d139_a_shop_is_told_before_its_products_are_hidden import (
    Clock,
    _drain,
    _hourly,
    _telegram,
    _with_email,
    clock,  # noqa: F401  (a fixture)
)
from tests.api.test_d140_who_asks_for_a_product_gets_an_answer import (
    LEFT,
    _answer,
    _ask,
    _groups,
    _slug,
    _told,
)
from tests.bazaar import A_PHONE, Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import (
    create_listing,
    image_bytes,
    listing_body,
    make_listing,
    render_product_pictures,
)
from tests.standins.smtp import SmtpStandIn


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


# == the pictures of a suspended shop ======================================================


def _worker(now: datetime | None = None) -> None:
    run_once(now or datetime.now(UTC), jobs=())


def _photos(db: DbSession, product_id: str) -> list[ProductImage]:
    db.rollback()
    return list(
        db.scalars(
            select(ProductImage)
            .where(ProductImage.product_id == uuid.UUID(product_id))
            .order_by(ProductImage.id)
            .execution_options(populate_existing=True)
        )
    )


def _public(photo: ProductImage) -> list[bool]:
    store = get_public_storage()
    return [store.exists(images.thumb_key(photo)), store.exists(images.main_key(photo))]


def _logo(db: DbSession, seller_id: str) -> str:
    db.rollback()
    key = db.scalar(select(Store.logo_key).where(Store.seller_id == uuid.UUID(seller_id)))
    assert key is not None
    return f"{key}-256.webp"


def _upload_logo(who: ApiClient, seller_id: str, side: int = 64) -> dict[str, Any]:
    sent = who.post(
        f"/seller/{seller_id}/store/logo",
        files={"file": ("l.png", image_bytes(size=(side, side)), "image/png")},
    )
    assert sent.status_code == 200, sent.text
    return dict(sent.json())


def _staff(bazaar: Bazaar, what: str) -> None:
    done = bazaar.staff.post(f"/admin/sellers/{bazaar.a_id}/{what}", json={"reason": "Looked at"})
    assert done.status_code == 200, done.text


def _named(kind: str) -> list[tuple[str, str]]:
    """What a backup of this moment would copy."""
    import psycopg

    with psycopg.connect(get_config().database_url.replace("+psycopg", "")) as conn:
        return [(ref.store, ref.key) for ref in file_references(conn) if ref.kind.startswith(kind)]


def test_while_a_shop_is_suspended_its_pictures_are_out_and_they_come_back(
    bazaar: Bazaar, db: DbSession
) -> None:
    listing = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], photos=2)
    other = make_listing(bazaar.b, bazaar.b_id, bazaar.catalog["electronics"], photos=1)
    ended = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], photos=1)
    end = bazaar.a.post(f"/seller/{bazaar.a_id}/listings/{ended['product_id']}/end")
    assert end.status_code == 200, end.text
    shared = str(bazaar.product["id"])
    added = bazaar.a.post(
        f"/seller/{bazaar.a_id}/products/{shared}/photos",
        files={"file": ("p.png", image_bytes(), "image/png")},
    )
    assert added.status_code == 202, added.text
    render_product_pictures(shared)
    _upload_logo(bazaar.a, bazaar.a_id)
    logo, public, private = _logo(db, bazaar.a_id), get_public_storage(), get_private_storage()
    before = {
        images.main_key(p): public.get(images.main_key(p))
        for p in _photos(db, listing["product_id"])
    }
    logo_bytes = public.get(logo)
    _staff(bazaar, "suspend")
    _worker()

    mine = _photos(db, listing["product_id"])
    assert [_public(p) for p in mine] == [[False, False]] * 2
    assert ApiClient().get(f"/media/{images.main_key(mine[0])}").status_code == 404
    real = next(p for p in _photos(db, shared) if p.seller_id is not None)
    assert _public(real) == [False, False]
    assert not public.exists(logo)
    # Nothing else goes: the other shop's, MarkX's own, and what the shop ended itself.
    for photo in [
        *_photos(db, other["product_id"]), *_photos(db, ended["product_id"]),
        *(p for p in _photos(db, shared) if p.seller_id is None),
    ]:  # fmt: skip
        assert _public(photo) == [True, True]
    # Nothing is lost: the originals and the rows, and a backup takes the logo from there.
    assert all(p.source_key and private.exists(p.source_key) for p in [*mine, real])
    assert private.get(f"logos-taken-down/{logo}") == logo_bytes
    assert ("private", f"logos-taken-down/{logo}") in _named("store_logo")
    assert ("public", logo) not in _named("store_logo")
    # The shop and staff still see the photos, through links of their own; the shop its logo.
    own = bazaar.a.get(f"/seller/{bazaar.a_id}/listings/{listing['product_id']}").json()
    assert "taken-down-pictures" in own["photos"][0]["thumb_url"]
    shown = bazaar.a.get(f"/seller/{bazaar.a_id}/store").json()["logo_url"]
    assert bazaar.a.http.get(shown).content == logo_bytes
    assert bazaar.b.http.get(shown).status_code == 404
    assert ApiClient().http.get(shown).status_code == 401

    _staff(bazaar, "reinstate")
    # Until the worker has been there, no page names a picture that is not there yet.
    slug = bazaar.a.get(f"/seller/{bazaar.a_id}/store").json()["slug"]
    assert ApiClient().get(f"/catalog/stores/{slug}").json()["logo_url"] is None
    assert ApiClient().get(f"/cards/stores/{slug}.jpg").status_code == 404
    _worker()
    assert ApiClient().get(f"/cards/stores/{slug}.jpg").status_code == 200
    for photo in _photos(db, listing["product_id"]):
        assert public.get(images.main_key(photo)) == before[images.main_key(photo)]
        assert photo.public_copies_removed_at is None
    assert public.get(logo) == logo_bytes
    assert ApiClient().get(f"/catalog/stores/{slug}").json()["logo_url"].endswith(logo)
    page = ApiClient().get(f"/catalog/products/{listing['slug']}")
    assert page.status_code == 200


def test_a_picture_that_arrives_while_the_shop_is_suspended_is_never_public(
    bazaar: Bazaar, db: DbSession
) -> None:
    body = listing_body(bazaar.catalog["electronics"])
    listing = create_listing(bazaar.a, bazaar.a_id, body, photos=1).json()
    _staff(bazaar, "suspend")
    _worker()  # it draws the photo, too
    (photo,) = _photos(db, listing["product_id"])
    assert (photo.status, _public(photo)) == ("ready", [False, False])
    _upload_logo(bazaar.a, bazaar.a_id)
    first = _logo(db, bazaar.a_id)
    assert not get_public_storage().exists(first)
    # Replaced while it is suspended: neither is public, then or later.
    _upload_logo(bazaar.a, bazaar.a_id, side=80)
    second = _logo(db, bazaar.a_id)
    _worker()
    assert not get_public_storage().exists(second)
    _staff(bazaar, "reinstate")
    _worker()
    assert [get_public_storage().exists(one) for one in (first, second)] == [False, True]
    (photo,) = _photos(db, listing["product_id"])
    assert _public(photo) == [True, True]


@pytest.mark.parametrize("lifted_first", [True, False])
def test_a_takedown_that_staff_lift_brings_nothing_of_a_suspended_shop_back(
    bazaar: Bazaar, db: DbSession, lifted_first: bool
) -> None:
    listing = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], photos=1)
    offer = f"/admin/offers/{listing['offer_id']}"
    assert bazaar.staff.post(f"{offer}/remove", json={"reason": "Looked at"}).status_code == 200
    steps = [
        lambda: bazaar.staff.post(f"{offer}/restore", json={"reason": "All is well"}),
        lambda: bazaar.staff.post(f"/admin/sellers/{bazaar.a_id}/suspend", json={"reason": "Why"}),
    ]
    for step in steps if lifted_first else reversed(steps):
        _worker()
        assert step().status_code == 200
    _worker()
    (photo,) = _photos(db, listing["product_id"])
    assert _public(photo) == [False, False]


@pytest.mark.parametrize("before_this_version", [False, True])
def test_a_suspended_shop_does_not_get_its_pictures_back_by_closing(
    bazaar: Bazaar, db: DbSession, before_this_version: bool
) -> None:
    listing = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], photos=1)
    _upload_logo(bazaar.a, bazaar.a_id)
    _staff(bazaar, "suspend")
    _worker()
    if before_this_version:
        db.execute(update(Seller).values(suspended_at=None))
        db.commit()
    closed = bazaar.a.post(f"/seller/{bazaar.a_id}/close")
    assert closed.status_code == 200, closed.text
    copies.sweep(db, datetime.now(UTC))
    db.commit()
    _worker()
    (photo,) = _photos(db, listing["product_id"])
    assert _public(photo) == [False, False]
    assert not get_public_storage().exists(_logo(db, bazaar.a_id))


def test_the_daily_look_finds_a_shop_that_was_suspended_before_and_what_went_halfway(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    listing = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], photos=1)
    _upload_logo(bazaar.a, bazaar.a_id)
    logo, public = _logo(db, bazaar.a_id), get_public_storage()
    # As the version before this one left it: no time, no message.
    db.execute(update(Seller).where(Seller.id == uuid.UUID(bazaar.a_id)).values(status="suspended"))
    db.commit()
    assert copies.sweep(db, datetime.now(UTC)) == 2
    db.commit()

    def refuses(*_: Any) -> None:
        raise StorageUnavailable("the store does not answer")

    with monkeypatch.context() as patch:
        patch.setattr(type(public), "delete", refuses)
        _worker()
    assert public.exists(logo)  # out by its row, and still there
    db.execute(update(Outbox).where(Outbox.status == "pending").values(status="failed"))
    db.commit()
    assert copies.sweep(db, datetime.now(UTC)) == 2
    db.commit()
    _worker()
    (photo,) = _photos(db, listing["product_id"])
    assert (public.exists(logo), _public(photo)) == (False, [False, False])
    assert copies.sweep(db, datetime.now(UTC)) == 0
    # And back, should the message about it be lost.
    db.execute(update(Seller).where(Seller.id == uuid.UUID(bazaar.a_id)).values(status="active"))
    db.commit()
    assert copies.sweep(db, datetime.now(UTC)) == 2
    db.commit()
    _worker()
    (photo,) = _photos(db, listing["product_id"])
    assert (public.exists(logo), _public(photo)) == (True, [True, True])


def test_no_logo_goes_while_a_backup_is_being_made(bazaar: Bazaar, db: DbSession) -> None:
    from tests.api.test_d137_what_the_second_look_left import _a_backup

    _upload_logo(bazaar.a, bazaar.a_id)
    logo = _logo(db, bazaar.a_id)
    _staff(bazaar, "suspend")
    now = datetime.now(UTC)
    with _a_backup():
        for minutes in (0, 5, 10):
            _worker(now + timedelta(minutes=minutes))
        assert get_public_storage().exists(logo)
        assert ("public", logo) in _named("store_logo")
    _worker(now + timedelta(minutes=20))
    assert not get_public_storage().exists(logo)


# == an owner who blocked the bot (D-139) ===================================================


@pytest.fixture
def prices(db: DbSession) -> Bazaar:
    from markx.offers.models import Offer
    from tests.api.test_d139_a_shop_is_told_before_its_products_are_hidden import START

    bazaar = Bazaar(db)
    db.execute(update(Offer).values(price_confirmed_at=START))
    db.query(Outbox).delete()
    db.commit()
    return bazaar


def _telegram_answers(monkeypatch: pytest.MonkeyPatch, code: PushErrorCode) -> list[int]:
    asked: list[int] = []

    class Refuses:
        provider = "stand-in"

        def send(self, *, telegram_id: int, **_: Any) -> None:
            asked.append(telegram_id)
            raise PushSendError(code, status=PushStatus.FAILED)

    monkeypatch.setattr("markx.worker.outbox.get_push_sender", lambda: Refuses())
    return asked


def test_an_owner_who_blocked_the_bot_gets_the_warning_by_email_once(
    prices: Bazaar, db: DbSession, clock: Clock, email_on: SmtpStandIn,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    _with_email(db)
    _telegram(db, A_PHONE, 7145)
    asked = _telegram_answers(monkeypatch, PushErrorCode.RECIPIENT_BLOCKED)
    _hourly(clock.day(11))
    _drain(clock.now)
    _drain(clock.now)
    assert (asked, len(email_on.taken)) == ([7145], 1)
    text = email_on.taken[0].message.get_body(("plain",)).get_content()
    assert "From 15 Mar 2027 buyers can no longer order" in text
    # The next warning asks Telegram first, again.
    _hourly(clock.day(13))
    _drain(clock.now)
    assert (asked, len(email_on.taken)) == ([7145, 7145], 2)


@pytest.mark.parametrize("why", ["not_blocked", "not_confirmed", "only_a_manager", "email_off"])
def test_nobody_else_gets_that_email(
    prices: Bazaar, db: DbSession, clock: Clock, email_on: SmtpStandIn,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch, why: str,
) -> None:  # fmt: skip
    from markx.sellers.models import SellerMember

    _with_email(db, confirmed=why != "not_confirmed")
    _telegram(db, A_PHONE, 7145)
    code = (
        PushErrorCode.INVALID_REQUEST if why == "not_blocked" else PushErrorCode.RECIPIENT_BLOCKED
    )
    asked = _telegram_answers(monkeypatch, code)
    if why == "only_a_manager":
        db.execute(
            update(SellerMember)
            .where(SellerMember.seller_id == uuid.UUID(prices.a_id))
            .values(role="manager")
        )
        db.commit()
    if why == "email_off":
        monkeypatch.setattr("markx.offers.reminders.get_config", get_config)
    _hourly(clock.day(11))
    _drain(clock.now)
    _drain(clock.now)
    assert (asked, email_on.taken) == ([7145], [])


def test_the_price_message_in_telegram_says_which_shop(
    prices: Bazaar,
    db: DbSession,
    clock: Clock,  # noqa: F811
) -> None:
    owner = _telegram(db, A_PHONE, 7146)
    db.execute(
        update(Store)
        .where(Store.seller_id == uuid.UUID(prices.a_id))
        .values(name="Alpha  {day} ሱቅ")  # a name fills in nothing
    )
    db.commit()
    _hourly(clock.day(11))
    _drain(clock.now)
    (sent,) = [m for m in read_dev_push_outbox() if m["telegram_id"] == 7146]
    assert sent["params"][texts.SHOP_PARAM] == "Alpha {day} ሱቅ"
    said = texts.render_telegram(sent["template"], sent["params"], "en")
    assert said.startswith(f"Shop: Alpha {{day}} ሱቅ\n{BRAND}: from 15 Mar 2027 buyers")
    assert texts.render_telegram(sent["template"], sent["params"], "am").startswith("ሱቅ፦ Alpha")
    # It is read when the message goes out, and kept with no notification.
    db.rollback()
    for note in db.scalars(select(Notification).where(Notification.user_id == owner.id)):
        assert texts.SHOP_PARAM not in note.params
    with pytest.raises(texts.UnsafeText):
        texts.render_telegram(sent["template"], {**sent["params"], "shop_name": "a\nb"}, "en")


def test_days_in_the_messages_are_the_rules_own(monkeypatch: pytest.MonkeyPatch) -> None:
    from markx.accounts import telegram_removal
    from markx.leaving import service as leaving
    from markx.orders import paying, received

    for module, name in ((received, "ANSWER_WITHIN"), (paying, "ANSWER_AFTER_END"),
                         (telegram_removal, "WAIT"), (leaving, "WAIT")):  # fmt: skip
        monkeypatch.setattr(module, name, timedelta(days=9))
    seen = 0
    for template in texts.TELEGRAM_TEXTS:
        params = {"order_code": "MX-7K3F9Q", "week_start": "2027-03-01", "first_day": "2027-03-01"}
        numbers = dict.fromkeys(set(texts.TELEGRAM_PLACEHOLDERS.values()) - set(params), 1)
        for language in ("en", "am"):
            said = texts.render_telegram(template, {**numbers, **params}, language)
            assert not [one for one in ("{", "7 days", "7 ቀናት") if one in said]
            seen += "9 days" in said or "9 ቀናት" in said
    assert seen >= 12


# == "MarkX has it now" after "not yet" (D-140) ================================================


def test_after_not_yet_staff_can_say_that_markx_has_it_and_who_was_told_hears_it_once(
    bazaar: Bazaar, db: DbSession
) -> None:
    one, two = bazaar.buyer("0911000501")[0], bazaar.buyer("0911000502")[0]
    first = _ask(one, "Sewing machine")
    _ask(one, "sewing machine!")
    _ask(ApiClient(ip="198.51.100.9"), "sewing machine", phone=LEFT)
    assert _answer(bazaar.staff, first, answer="not_yet").status_code == 200
    late = _ask(two, "Sewing machine")
    assert [n.template for n in _told(db)] == ["request.not_yet"]
    (answered,) = _groups(bazaar.staff, "answered")
    assert {r["answer"] for r in answered["requests"]} == {"not_yet"}

    # "Not yet" once more says nothing new to those who have heard it.
    again = _answer(bazaar.staff, answered["id"], answer="not_yet", until=answered["last_at"])
    assert (again.status_code, error_code(again)) == (409, "request_already_answered")
    slug = _slug(db)
    better = _answer(bazaar.staff, answered["id"], answer="added", product=slug)
    assert better.status_code == 200, better.text
    assert better.json()["answered"] == 4
    said = [(n.template, n.params.get("product_slug")) for n in _told(db)]
    assert said == [("request.not_yet", None), ("request.added", slug), ("request.added", slug)]
    assert len({n.user_id for n in _told(db) if n.template == "request.added"}) == 2

    # Once: whoever has heard that MarkX has it does not hear it again.
    for kind in ({"answer": "added", "product": slug}, {"answer": "not_yet"}):
        refused = _answer(bazaar.staff, late, **kind)
        assert (refused.status_code, error_code(refused)) == (409, "request_already_answered")
    assert len(_told(db)) == 3
    # Whoever only left a number still waits for a call, and staff read the new answer.
    (waits,) = _groups(bazaar.staff, "to_call")
    assert waits["requests"][0]["answer"] == "added"


def test_a_number_goes_90_days_after_the_first_answer_whatever_was_said_later(
    bazaar: Bazaar, db: DbSession
) -> None:
    left = _ask(ApiClient(), "Loom", phone=LEFT)
    assert _answer(bazaar.staff, left, answer="not_yet").status_code == 200
    then = datetime.now(UTC) - timedelta(days=89)
    db.execute(update(ProductRequest).values(answered_at=then))
    db.commit()
    assert _answer(bazaar.staff, left, answer="added", product=_slug(db)).status_code == 200
    db.rollback()
    row = db.scalars(select(ProductRequest)).one()
    assert (row.answer, row.not_yet_at) == ("added", then)
    now = datetime.now(UTC)
    requests.forget_numbers(db, now - timedelta(days=90), now)
    assert row.contact_phone is not None
    requests.forget_numbers(db, now - timedelta(days=88), now)
    assert row.contact_phone is None
