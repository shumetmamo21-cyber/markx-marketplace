"""D-210: a shop passes its own posts on to the bot, and they become its goods. Every test here fails on
the code before, which left a photo and a passed-on post without an answer."""

from __future__ import annotations

import io
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import User
from markx.catalog.models import Product, ProductVariant
from markx.leaving import service as leaving
from markx.notifications import service as notifications
from markx.notifications.models import Notification, Outbox
from markx.notifications.post_texts import BROUGHT
from markx.notifications.push import dev_push_outbox_path
from markx.offers.models import Inventory, Offer
from markx.posts import arriving, drafts, photos
from markx.posts.models import BroughtChannel, BroughtMessage, BroughtPhoto, BroughtPost
from markx.sellers.models import SellerMember
from markx.worker.runner import run_once
from tests import telegram_play as telegram
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code

OWNER_TG = 700_210_001
CHANNEL = -1_001_234_567_890
PHONE = "Samsung Galaxy A15\n128GB, አዲስ\nዋጋ፦ 12,500 ብር\n☎️ 0911 00 23 45\n@abol_mobile"


@pytest.fixture
def bazaar(db: DbSession, telegram_linking: Any) -> Bazaar:
    made = Bazaar(db, stock=5)
    _connect(db, made.a, OWNER_TG)
    return made


def _connect(db: DbSession, shop: ApiClient, tg: int) -> None:
    me = shop.get("/me").json()["id"]
    db.execute(
        update(User)
        .where(User.id == me)
        .values(telegram_id=tg, bound_telegram_id=tg, telegram_linked_at=func.now())
    )
    db.commit()


def _picture(name: str, colour: str = "#c8102e") -> None:
    folder: Path = dev_push_outbox_path().parent / "telegram-files"
    folder.mkdir(parents=True, exist_ok=True)
    out = io.BytesIO()
    Image.new("RGB", (900, 700), colour).save(out, "JPEG")
    (folder / name).write_bytes(out.getvalue())


NOTHING = {"ok": True}
_numbers = iter(range(1, 10**9))


def _pass_on(
    words: str | None = None, *, photo: str | None = None, album: str | None = None,
    tg: int = OWNER_TG, channel: int | None = CHANNEL, post: int | None = None, title: str = "Abol",
) -> dict[str, Any]:  # fmt: skip
    number = next(_numbers)
    message: dict[str, Any] = {"message_id": number}
    if channel is not None:
        message["forward_origin"] = {
            "type": "channel", "date": 1_700_000_000, "message_id": post or number,
            "chat": {"id": channel, "type": "channel", "title": title, "username": "abol_mobile"},
        }  # fmt: skip
    if photo is not None:
        message["photo"] = [
            {"file_id": f"{photo}-small", "file_unique_id": f"s{photo}", "width": 90, "height": 70},
            {"file_id": photo, "file_unique_id": f"u{photo}", "width": 900, "height": 700},
        ]
    if album is not None:
        message["media_group_id"] = album
    if words is not None:
        message["caption" if photo else "text"] = words
    return telegram.send_message(tg, message)


def _later(seconds: int = 30) -> datetime:
    return datetime.now(UTC) + timedelta(seconds=seconds)


def _arrive(db: DbSession) -> list[dict[str, Any]]:
    """Nobody sends anything more; the worker comes by. What each person is told."""
    before = set(db.scalars(select(Notification.id).where(Notification.template == BROUGHT)))
    arriving.sort_out(db, _later())
    photos.fetch(db, _later())
    db.commit()
    return [
        dict(one.params)
        for one in db.scalars(select(Notification).where(Notification.template == BROUGHT))
        if one.id not in before
    ]


def _page(shop: ApiClient, seller_id: str, **query: Any) -> dict[str, Any]:
    answer = shop.get(f"/seller/{seller_id}/posts", params=query)
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _for_all(bazaar: Bazaar, **more: Any) -> None:
    said = {"pieces": 3, "condition": "new", "own": True, **more}
    answer = bazaar.a.put(f"/seller/{bazaar.a_id}/posts/for-all", json=said)
    assert answer.status_code == 200, answer.text


def _put_up(bazaar: Bazaar, db: DbSession, **body: Any) -> dict[str, int]:
    answer = bazaar.a.post(f"/seller/{bazaar.a_id}/posts/put-up", json=body)
    assert answer.status_code == 200, answer.text
    while drafts.put_up_wanted(db, _later(120)):
        pass
    db.commit()
    return dict(answer.json())


def _category(bazaar: Bazaar, draft: dict[str, Any]) -> None:
    answer = bazaar.a.patch(
        f"/seller/{bazaar.a_id}/posts/{draft['id']}",
        json={"category_id": bazaar.catalog["phones"]},
    )
    assert answer.json()["missing"] == [], answer.text


def test_an_album_with_one_text_becomes_one_product(bazaar: Bazaar, db: DbSession) -> None:
    for name in ("one", "two", "three"):
        _picture(name)
    # Nobody waits for anything: Telegram gets its answer at once, and it says nothing.
    assert _pass_on(PHONE, photo="one", album="g1") == NOTHING
    assert _pass_on(photo="two", album="g1") == NOTHING
    assert _pass_on(photo="three", album="g1") == NOTHING
    assert db.scalar(select(func.count()).select_from(BroughtPost)) == 0
    # While more may come, nothing is put together.
    assert arriving.sort_out(db, datetime.now(UTC)) == 0
    (told,) = _arrive(db)
    assert (told["drafts"], told["ready"], told["need"]) == (1, 1, 0)
    assert db.scalar(select(func.count()).select_from(BroughtMessage)) == 0

    # What holds for all is asked once, above them, and is missing at none of them.
    assert _page(bazaar.a, bazaar.a_id)["drafts"][0]["missing"] == []
    _for_all(bazaar)
    page = _page(bazaar.a, bazaar.a_id)
    assert page["counts"] == {"all": 1, "ready": 1, "need": 0, "wanted": 0}
    (draft,) = page["drafts"]
    assert draft["title"] == "Samsung Galaxy A15"
    assert draft["price_santim"] == 1_250_000
    assert (draft["condition"], draft["missing"]) == ("new", [])
    assert [photo["state"] for photo in draft["photos"]] == ["ready"] * 3
    # The number and the name of the channel stay out, and the shop sees that.
    assert "0911" not in draft["description"]
    assert "abol_mobile" not in draft["description"]
    assert len(draft["left_out"]) == 2
    # The price has its own place; in the words it would be wrong after the next change.
    assert "12,500" not in draft["description"]
    # Its photo opens for the shop and for nobody else.
    url = draft["photos"][0]["url"].removeprefix("/api/v1")
    shown = bazaar.a.get(url)
    assert shown.status_code == 200
    assert shown.headers["content-type"] == "image/webp"
    assert error_code(bazaar.b.get(url)) == "photo_link_invalid"

    # Nothing is on sale before somebody of the shop has pressed it.
    assert db.scalar(select(Product.id).where(Product.listing_key.like("post-%"))) is None
    assert _put_up(bazaar, db) == {"up": 1, "need": 0}
    product = db.scalar(select(Product).where(Product.listing_key.like("post-%")))
    assert product is not None
    offer = bazaar.a.get(f"/seller/{bazaar.a_id}/listings/{product.id}").json()
    assert offer["price_santim"] == 1_250_000
    assert len(offer["photos"]) == 3
    assert _page(bazaar.a, bazaar.a_id)["counts"]["all"] == 0
    # Its words and photos are gone from the drafts.
    assert db.scalar(select(func.count()).select_from(BroughtPhoto)) == 0
    assert db.scalar(select(BroughtPost.words)) == ""


def test_the_same_post_again_makes_no_second_draft_and_no_second_product(
    bazaar: Bazaar, db: DbSession
) -> None:
    _picture("one")
    _pass_on(PHONE, photo="one", post=77)
    assert _arrive(db)[0]["drafts"] == 1
    _pass_on(PHONE, photo="one", post=77)
    (told,) = _arrive(db)
    assert (told["drafts"], told["again"]) == (0, 1)
    _for_all(bazaar)
    _put_up(bazaar, db)
    _pass_on(PHONE, photo="one", post=77)
    (told,) = _arrive(db)
    assert (told["drafts"], told["again"]) == (0, 1)
    # Pressed twice, it goes up once.
    assert _put_up(bazaar, db) == {"up": 0, "need": 0}
    assert db.scalar(select(func.count()).where(Product.listing_key.like("post-%"))) == 1


def test_what_markx_is_not_sure_of_it_asks(bazaar: Bazaar, db: DbSession) -> None:
    _picture("one")
    _pass_on("iPhone 13\nከ 45,000 ወደ 42,000 ብር", photo="one")
    _pass_on("መልካም በዓል ለሁላችሁም! 🎉")
    _pass_on("Nike ጫማ 2,500 ብር\nSamsung TV 40,000 ብር", photo="one")
    (told,) = _arrive(db)
    assert (told["drafts"], told["ready"], told["need"], told["no_goods"]) == (2, 0, 2, 1)
    _for_all(bazaar)
    drafts_ = {one["title"]: one for one in _page(bazaar.a, bazaar.a_id)["drafts"]}
    phone = drafts_["iPhone 13"]
    assert phone["missing"] == ["prices"]
    assert phone["prices"] == [4_500_000, 4_200_000]
    (two,) = [one for name, one in drafts_.items() if name != "iPhone 13"]
    assert "several" in two["missing"]
    assert _put_up(bazaar, db) == {"up": 0, "need": 2}
    changed = bazaar.a.patch(
        f"/seller/{bazaar.a_id}/posts/{phone['id']}", json={"price_santim": 4_200_000}
    )
    assert changed.json()["missing"] == []
    assert _put_up(bazaar, db) == {"up": 1, "need": 1}
    assert db.scalar(
        select(Offer.price_santim).join(Product, Product.listing_key == f"post-{uuid.UUID(phone['id']).hex}")
        .order_by(Offer.created_at.desc()).limit(1)
    ) == 4_200_000  # fmt: skip


def test_sizes_and_colours_of_a_post_are_counted_each(bazaar: Bazaar, db: DbSession) -> None:
    _picture("one")
    _pass_on("የሴቶች ጫማ\nቁጥር 37, 38, 39\nቀለም: ጥቁር, ነጭ\nዋጋ 2,300 ብር", photo="one")
    _arrive(db)
    _for_all(bazaar, pieces=2)
    (draft,) = _page(bazaar.a, bazaar.a_id)["drafts"]
    assert (draft["sizes"], draft["colours"]) == (["37", "38", "39"], ["black", "white"])
    _category(bazaar, draft)
    _put_up(bazaar, db)
    assert _page(bazaar.a, bazaar.a_id)["drafts"] == []
    product = db.scalar(select(Product).where(Product.listing_key.like("post-%")))
    assert product is not None
    assert product.choices == [{"kind": "size"}, {"kind": "colour"}]
    held = db.scalars(
        select(Inventory.on_hand)
        .join(Offer, Offer.id == Inventory.offer_id)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .where(ProductVariant.product_id == product.id)
    )
    assert list(held) == [2] * 6


def test_what_is_never_sold_is_refused_here_too(bazaar: Bazaar, db: DbSession) -> None:
    made = bazaar.staff.post(
        "/admin/catalog/restricted-terms",
        json={"term": "pistol", "reason": "Weapons are illegal to sell"},
    )
    assert made.status_code == 201, made.text
    _picture("one")
    _pass_on("Pistol, ሽጉጥ\nዋጋ 50,000 ብር", photo="one")
    _arrive(db)
    (draft,) = _page(bazaar.a, bazaar.a_id)["drafts"]
    _for_all(bazaar)
    _category(bazaar, draft)
    _put_up(bazaar, db)
    (draft,) = _page(bazaar.a, bazaar.a_id)["drafts"]
    assert draft["problem"]["code"] == "restricted_goods"
    assert db.scalar(select(func.count()).where(Product.listing_key.like("post-%"))) == 0


def test_only_who_may_put_up_goods_brings_posts(bazaar: Bazaar, db: DbSession) -> None:
    _picture("one")
    stranger = _pass_on(PHONE, photo="one", tg=700_210_999)
    assert "ሱቅ" in stranger["text"]
    assert stranger["reply_markup"]["inline_keyboard"][0][0]["url"].endswith("/selling")
    # A hundred posts get one answer.
    assert _pass_on(PHONE, photo="one", tg=700_210_999) == NOTHING
    assert db.scalar(select(func.count()).select_from(BroughtMessage)) == 0
    for path in ("posts", "posts?only=need"):
        assert bazaar.b.get(f"/seller/{bazaar.a_id}/{path}").status_code in (403, 404)


def test_nothing_goes_up_before_the_shop_says_that_the_posts_are_its_own(
    bazaar: Bazaar, db: DbSession
) -> None:
    _picture("one")
    _pass_on(PHONE, photo="one")
    _arrive(db)
    _for_all(bazaar, own=False)
    refused = bazaar.a.post(f"/seller/{bazaar.a_id}/posts/put-up", json={})
    assert (refused.status_code, error_code(refused)) == (409, "posts_own_first")
    _for_all(bazaar)
    # Said once; it holds for what comes later.
    _for_all(bazaar, own=False, pieces=4)
    assert _page(bazaar.a, bazaar.a_id)["for_all"]["own"] is True
    assert _put_up(bazaar, db)["up"] == 1


def test_a_photo_that_does_not_come_is_named_and_asked_for_again(
    bazaar: Bazaar, db: DbSession
) -> None:
    _picture("one")
    _pass_on(PHONE, photo="one", album="g")
    _pass_on(photo="lost", album="g")
    _arrive(db)
    _for_all(bazaar)
    (draft,) = _page(bazaar.a, bazaar.a_id)["drafts"]
    assert [photo["state"] for photo in draft["photos"]] == ["ready", "failed"]
    assert draft["missing"] == ["photo_failed"]
    _picture("lost")
    lost = draft["photos"][1]["id"]
    again = bazaar.a.post(f"/seller/{bazaar.a_id}/posts/{draft['id']}/photos/{lost}/again")
    assert again.json()["photos"][1]["state"] == "waiting"
    photos.fetch(db, _later())
    db.commit()
    assert _page(bazaar.a, bazaar.a_id)["drafts"][0]["missing"] == []


def test_telegram_away_is_asked_again_later_and_a_hundred_photos_take_turns(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    def away(file_id: str) -> bytes:
        raise photos.NotNow("TimeoutError")

    monkeypatch.setattr(photos, "_fetch", away)
    for n in range(12):
        _picture(f"n{n}")
        _pass_on(f"Nokia 10{n}\nዋጋ 1,5{n:02d} ብር", photo=f"n{n}")
    _arrive(db)
    # One question, not twelve that each wait for their end.
    assert db.scalars(select(BroughtPhoto.tries).order_by(BroughtPhoto.tries.desc())).all()[:2] == [
        1,
        0,
    ]
    monkeypatch.undo()
    db.execute(update(BroughtPhoto).values(due_at=func.now()))
    assert photos.fetch(db, _later()) == photos.PHOTOS_IN_A_TURN
    while photos.fetch(db, _later()):
        pass
    db.commit()
    assert set(db.scalars(select(BroughtPhoto.state))) == {"ready"}


def test_two_shops_with_posts_of_one_channel_wait_for_staff(bazaar: Bazaar, db: DbSession) -> None:
    other = 700_210_002
    _connect(db, bazaar.b, other)
    _picture("one")
    _pass_on(PHONE, photo="one")
    _arrive(db)
    _for_all(bazaar)
    _pass_on("Tecno Spark 20\nዋጋ 15,000 ብር", photo="one", tg=other)
    _arrive(db)
    for shop, seller_id in ((bazaar.a, bazaar.a_id), (bazaar.b, bazaar.b_id)):
        (draft,) = _page(shop, seller_id)["drafts"]
        assert "channel_held" in draft["missing"]
    assert _put_up(bazaar, db)["up"] == 0
    (channel,) = bazaar.staff.get("/admin/brought-channels").json()
    assert {one["state"] for one in channel["shops"]} == {"held"}
    for seller_id, allow in ((bazaar.a_id, True), (bazaar.b_id, False)):
        answer = bazaar.staff.post(
            f"/admin/brought-channels/{channel['channel_id']}/{seller_id}",
            json={"allow": allow, "note": "asked the owner of the channel"},
        )
        assert answer.status_code == 200, answer.text
    assert _put_up(bazaar, db)["up"] == 1
    assert "channel_refused" in _page(bazaar.b, bazaar.b_id)["drafts"][0]["missing"]
    assert set(db.scalars(select(BroughtChannel.state))) == {"allowed", "refused"}


def test_a_draft_that_nobody_touches_goes_after_thirty_days(bazaar: Bazaar, db: DbSession) -> None:
    _picture("one")
    _pass_on(PHONE, photo="one")
    _arrive(db)
    assert drafts.prune(db, _later() + timedelta(days=29)) == 0
    assert drafts.prune(db, _later() + timedelta(days=30)) == 1
    db.commit()
    assert _page(bazaar.a, bazaar.a_id)["counts"]["all"] == 0
    # Then the same post may come again.
    _pass_on(PHONE, photo="one")
    assert _arrive(db)[0]["drafts"] == 1


def test_a_pasted_post_fills_in_what_it_says(bazaar: Bazaar) -> None:
    answer = bazaar.a.post(f"/seller/{bazaar.a_id}/posts/read", json={"text": PHONE})
    assert answer.status_code == 200, answer.text
    read = answer.json()
    assert (read["title"], read["price_santim"]) == ("Samsung Galaxy A15", 1_250_000)
    assert read["category_id"] is not None
    assert "0911" not in read["description"]


def test_whoever_works_in_two_shops_says_for_which_one(bazaar: Bazaar, db: DbSession) -> None:
    me = bazaar.a.get("/me").json()["id"]
    db.add(SellerMember(seller_id=uuid.UUID(bazaar.b_id), user_id=uuid.UUID(me), role="manager"))
    db.commit()
    _picture("one")
    asked = _pass_on(PHONE, photo="one", album="g")
    buttons = [row[0] for row in asked["reply_markup"]["inline_keyboard"]]
    assert {one["text"] for one in buttons} == {"Alpha", "Beta"}
    # Asked once, and nothing is lost meanwhile.
    assert _pass_on(photo="one", album="g") == NOTHING
    assert _arrive(db) == []
    beta = next(one["callback_data"] for one in buttons if one["text"] == "Beta")
    assert "Beta" in telegram.press(OWNER_TG, beta)["text"]
    (told,) = _arrive(db)
    assert (told["seller_id"], told["drafts"]) == (bazaar.b_id, 1)
    # A shop that is not theirs is none.
    assert "Beta" not in telegram.press(OWNER_TG, f"b:{uuid.uuid4().hex}")["text"]


def test_whoever_left_the_team_puts_nothing_up(bazaar: Bazaar, db: DbSession) -> None:
    _picture("one")
    _pass_on(PHONE, photo="one")
    _arrive(db)
    _for_all(bazaar)
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/posts/put-up", json={}).json()["up"] == 1
    db.execute(update(SellerMember).values(is_active=False))
    db.commit()
    drafts.put_up_wanted(db, _later(120))
    db.commit()
    post = db.scalars(select(BroughtPost)).one()
    db.refresh(post)
    assert (post.state, (post.problem or {})["code"]) == ("draft", "seller_not_found")
    assert db.scalar(select(func.count()).where(Product.listing_key.like("post-%"))) == 0


def test_messages_about_orders_do_not_wait_for_photos(bazaar: Bazaar, db: DbSession) -> None:
    """A hundred posts of one shop, and an order that comes meanwhile: with the next turn of the worker
    its message is there, although most photos are not."""
    for n in range(30):
        _picture(f"m{n}")
        _pass_on(f"Nokia 2{n:02d}\nዋጋ 1,5{n:02d} ብር", photo=f"m{n}")
    arriving.sort_out(db, _later())
    db.commit()
    db.execute(update(BroughtPhoto).values(due_at=func.now() - timedelta(minutes=1)))
    notifications.notify(
        db,
        uuid.UUID(bazaar.a.get("/me").json()["id"]),
        "seller.back_open",
        {"seller_id": bazaar.a_id},
    )
    db.commit()
    began = time.monotonic()
    run_once()
    assert time.monotonic() - began < 12
    db.rollback()
    waiting = db.scalar(select(func.count()).where(BroughtPhoto.state == "waiting"))
    assert waiting is not None
    assert waiting >= 30 - photos.PHOTOS_IN_A_TURN
    sent = db.scalars(select(Outbox.status).where(Outbox.topic == notifications.TOPIC_PUSH)).all()
    assert sent
    assert "pending" not in sent


def test_when_the_owner_goes_the_drafts_of_the_closed_shop_go_too(
    bazaar: Bazaar, db: DbSession
) -> None:
    _picture("one")
    _pass_on(PHONE, photo="one")
    _arrive(db)
    _pass_on(PHONE, photo="one", post=5)
    me = uuid.UUID(bazaar.a.get("/me").json()["id"])
    leaving._forget_drafts(db, [uuid.UUID(bazaar.a_id)], me)
    db.commit()
    assert db.scalar(select(func.count()).select_from(BroughtPost)) == 0
    assert db.scalar(select(func.count()).select_from(BroughtPhoto)) == 0
    assert db.scalar(select(func.count()).select_from(BroughtChannel)) == 0
    left = db.scalars(select(Outbox).where(Outbox.topic == leaving.TOPIC_FILES)).one()
    assert len(left.payload["keys"]) == 2
