"""D-210, after the independent review: each of these went wrong in the first version."""

from __future__ import annotations

import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import User
from markx.catalog.models import Product
from markx.core.db import session_scope
from markx.core.storage import StorageUnavailable, get_private_storage
from markx.notifications.texts import render_telegram
from markx.offers import listings
from markx.posts import arriving, channels, drafts, photos
from markx.posts.models import BroughtMessage, BroughtPhoto, BroughtPost, ChannelState
from markx.sellers.models import SellerMember
from markx.worker import jobs
from markx.worker.runner import run_once
from tests import telegram_play as telegram
from tests.api.test_d210_posts_become_goods import (
    CHANNEL,
    OWNER_TG,
    PHONE,
    _arrive,
    _connect,
    _for_all,
    _later,
    _page,
    _pass_on,
    _picture,
    _put_up,
    bazaar,
)
from tests.bazaar import Bazaar

__all__ = ["bazaar"]
OTHER_TG = 700_210_002


def _products(db: DbSession) -> int:
    db.rollback()
    return db.scalar(select(func.count()).where(Product.listing_key.like("post-%"))) or 0


def _job(name: str) -> jobs.Job:
    return next(one for one in jobs.JOBS if one.name == name)


def _beta(bazaar: Bazaar, **more: Any) -> dict[str, int]:
    said = {"pieces": 1, "condition": "new", "own": True, **more}
    assert bazaar.b.put(f"/seller/{bazaar.b_id}/posts/for-all", json=said).status_code == 200
    return dict(bazaar.b.post(f"/seller/{bazaar.b_id}/posts/put-up", json={}).json())


# -- the worker ------------------------------------------------------------------------------------------


def test_storage_that_is_away_stops_nobody_for_good(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("one", "two", "three"):
        _picture(name)
    _pass_on("Samsung Galaxy A15\nዋጋ 11,500 ብር", photo="one", post=1)
    _pass_on("Samsung Galaxy A16\nዋጋ 11,600 ብር", photo="two", post=2)
    _arrive(db)
    _for_all(bazaar)
    up = bazaar.a.post(f"/seller/{bazaar.a_id}/posts/put-up", json={}).json()
    assert up == {"up": 2, "need": 0}
    real, calls = listings.create_listing, []

    def away_the_second_time(*args: Any, **more: Any) -> Any:
        calls.append(1)
        if len(calls) == 2:
            raise StorageUnavailable("unreachable")
        return real(*args, **more)

    monkeypatch.setattr(listings, "create_listing", away_the_second_time)
    now = datetime.now(UTC) + timedelta(seconds=5)
    jobs.run_due_jobs(now, [_job("posts.put_up")])
    monkeypatch.setattr(listings, "create_listing", real)
    # It is back. Another shop puts something up too.
    _connect(db, bazaar.b, OTHER_TG)
    _pass_on(
        "Samsung Galaxy A17\nዋጋ 11,700 ብር", photo="three", tg=OTHER_TG, channel=-100999, post=3
    )
    _arrive(db)
    assert _beta(bazaar)["up"] == 1
    for _ in range(4):
        now += timedelta(minutes=2)
        jobs.run_due_jobs(now, [_job("posts.put_up")])
    assert _products(db) == 3


def test_a_file_goes_only_after_what_it_was_deleted_for(bazaar: Bazaar, db: DbSession) -> None:
    _picture("one")
    _pass_on(PHONE, photo="one")
    _arrive(db)
    key = db.scalar(select(BroughtPhoto.file_key))
    assert key is not None
    (draft,) = _page(bazaar.a, bazaar.a_id)["drafts"]
    with session_scope() as own:
        drafts.throw_away(own, uuid.UUID(bazaar.a_id), [uuid.UUID(draft["id"])])
        assert get_private_storage().get(key)  # it can still be undone
        own.rollback()
    assert len(_page(bazaar.a, bazaar.a_id)["drafts"]) == 1
    path = f"/seller/{bazaar.a_id}/posts/throw-away"
    assert bazaar.a.post(path, json={"ids": [draft["id"]]}).status_code == 200
    run_once()
    with pytest.raises(LookupError):
        get_private_storage().get(key)


def test_a_draft_whose_photo_is_gone_goes_back_and_stops_nobody(
    bazaar: Bazaar, db: DbSession
) -> None:
    _picture("one")
    _picture("two")
    _pass_on("Samsung Galaxy A15\nዋጋ 11,500 ብር", photo="one", post=1)
    _arrive(db)
    gone = db.scalar(select(BroughtPhoto.file_key))
    _pass_on("Samsung Galaxy A16\nዋጋ 11,600 ብር", photo="two", post=2)
    _arrive(db)
    _for_all(bazaar)
    get_private_storage().delete(str(gone))
    _put_up(bazaar, db)
    assert _products(db) == 1
    (left,) = _page(bazaar.a, bazaar.a_id)["drafts"]
    assert (left["state"], left["missing"]) == ("draft", ["photo_failed"])
    photo = left["photos"][0]["id"]
    again = f"/seller/{bazaar.a_id}/posts/{left['id']}/photos/{photo}/again"
    assert bazaar.a.post(again).status_code in (200, 204)
    photos.fetch(db, _later())
    db.commit()
    _put_up(bazaar, db)
    assert _products(db) == 2


def test_an_order_for_two_shops_beside_the_worker(bazaar: Bazaar, db: DbSession) -> None:
    """A checkout locks its shops in ascending order; the worker holds one shop at a time (AGENTS.md)."""
    first, second = sorted([bazaar.a_id, bazaar.b_id])
    tg = {bazaar.a_id: OWNER_TG, bazaar.b_id: OTHER_TG}
    _connect(db, bazaar.b, OTHER_TG)
    _picture("one")
    _pass_on(PHONE, photo="one", tg=tg[second], channel=-1001, post=1)
    time.sleep(0.05)
    _pass_on(PHONE, photo="one", tg=tg[first], channel=-1002, post=2)
    wrong: list[str] = []
    lock = text("select id from sellers where id = :id for no key update")

    def worker() -> None:
        for outcome in jobs.run_due_jobs(_later(), [_job("posts.sort_out")]):
            if not outcome.ok:
                wrong.append(str(outcome.error))

    with session_scope() as checkout:
        checkout.execute(lock, {"id": first})
        beside = threading.Thread(target=worker)
        beside.start()
        time.sleep(0.5)
        checkout.execute(text("set local lock_timeout = '15s'"))
        checkout.execute(lock, {"id": second})
    beside.join()
    worker()
    assert wrong == []
    assert db.scalar(select(func.count()).select_from(BroughtPost)) == 2


def test_who_has_not_said_for_which_shop_stands_in_nobodys_way(
    bazaar: Bazaar, db: DbSession
) -> None:
    for n in range(25):
        telegram_id = 800_000_000 + n
        who = User(
            phone=f"+2519778800{n:02d}", telegram_id=telegram_id, bound_telegram_id=telegram_id,
            telegram_linked_at=datetime.now(UTC),
        )  # fmt: skip
        db.add(who)
        db.flush()
        for shop in (bazaar.a_id, bazaar.b_id):
            db.add(SellerMember(seller_id=uuid.UUID(shop), user_id=who.id, role="manager"))
        before = datetime.now(UTC) - timedelta(minutes=5)
        db.add(BroughtMessage(telegram_id=telegram_id, message_id=1, words="x", created_at=before))
    db.commit()
    _picture("one")
    _pass_on(PHONE, photo="one")
    assert len(_arrive(db)) == 1


def test_every_old_draft_goes_and_one_that_staff_look_at_waits(
    bazaar: Bazaar, db: DbSession
) -> None:
    old = datetime.now(UTC) - timedelta(days=31)
    shop = uuid.UUID(bazaar.a_id)
    db.add_all([BroughtPost(seller_id=shop, words=f"{n}", touched_at=old) for n in range(450)])
    channels.brings(db, uuid.UUID(bazaar.b_id), -7, "x", None)
    assert channels.brings(db, shop, -7, "x", None).state == ChannelState.HELD
    db.add(BroughtPost(seller_id=shop, words="held", channel_id=-7, touched_at=old))
    db.commit()
    now = datetime.now(UTC) + timedelta(seconds=5)
    while jobs.run_due_jobs(now, [_job("posts.prune")])[0].more:
        pass
    db.rollback()
    assert db.scalars(select(BroughtPost.words)).all() == ["held"]


# -- the same post ---------------------------------------------------------------------------------------


def test_a_late_piece_of_an_album_joins_its_draft(bazaar: Bazaar, db: DbSession) -> None:
    """Telegram delivers again what it could not deliver the first time, and that may be minutes later."""
    for name in ("one", "two", "three"):
        _picture(name)
    _pass_on(photo="one", album="g1", post=10)
    _arrive(db)
    _pass_on(PHONE, photo="two", album="g1", post=11)
    _pass_on(photo="three", album="g1", post=12)
    _arrive(db)
    (draft,) = _page(bazaar.a, bazaar.a_id)["drafts"]
    assert (len(draft["photos"]), draft["title"], draft["price_santim"]) == (
        3, "Samsung Galaxy A15", 1_250_000,
    )  # fmt: skip


def test_two_posts_that_share_one_picture_are_two(bazaar: Bazaar, db: DbSession) -> None:
    """Sent from the phone and not from a channel: the shop's table of sizes is in both albums."""
    for name in ("one", "two", "chart"):
        _picture(name)
    _pass_on("የሴቶች ጫማ\nዋጋ 2,300 ብር", photo="one", album="a", channel=None)
    _pass_on(photo="chart", album="a", channel=None)
    _pass_on("የወንዶች ቦርሳ\nዋጋ 1,900 ብር", photo="two", album="b", channel=None)
    _pass_on(photo="chart", album="b", channel=None)
    (told,) = _arrive(db)
    assert (told["drafts"], told["again"]) == (2, 0)


def test_the_same_post_with_the_senders_name_hidden_is_the_same(
    bazaar: Bazaar, db: DbSession
) -> None:
    _picture("one")
    _pass_on(PHONE, photo="one", post=1)
    _arrive(db)
    _pass_on(PHONE, photo="one", channel=None)
    (told,) = _arrive(db)
    assert (told["drafts"], told["again"]) == (0, 1)
    # Also once it is a product.
    _for_all(bazaar)
    _put_up(bazaar, db)
    _pass_on(PHONE, photo="one", channel=None)
    (told,) = _arrive(db)
    assert (told["drafts"], told["again"]) == (0, 1)


def test_what_staff_decided_holds_with_the_senders_name_hidden(
    bazaar: Bazaar, db: DbSession
) -> None:
    _connect(db, bazaar.b, OTHER_TG)
    _picture("one")
    _pass_on(PHONE, photo="one", post=1)
    _arrive(db)
    _for_all(bazaar)
    _pass_on(PHONE, photo="one", post=1, tg=OTHER_TG)
    _arrive(db)
    for seller_id, allow in ((bazaar.a_id, True), (bazaar.b_id, False)):
        path = f"/admin/brought-channels/{CHANNEL}/{seller_id}"
        answer = bazaar.staff.post(path, json={"allow": allow, "note": "Asked by telephone."})
        assert answer.status_code == 200
    (old,) = _page(bazaar.b, bazaar.b_id)["drafts"]
    bazaar.b.post(f"/seller/{bazaar.b_id}/posts/throw-away", json={"ids": [old["id"]]})
    _pass_on(PHONE, photo="one", channel=None, tg=OTHER_TG)
    _arrive(db)
    assert _beta(bazaar)["up"] == 0
    (draft,) = _page(bazaar.b, bazaar.b_id)["drafts"]
    assert draft["missing"] == ["channel_refused"]


def test_the_next_shop_is_looked_at_also_where_the_one_before_was_refused(
    bazaar: Bazaar, db: DbSession
) -> None:
    first = channels.brings(db, uuid.UUID(bazaar.a_id), -7, "x", None)
    first.state = ChannelState.REFUSED.value
    db.flush()
    second = channels.brings(db, uuid.UUID(bazaar.b_id), -7, "x", None)
    assert (first.state, second.state) == (ChannelState.REFUSED, ChannelState.HELD)


# -- what the shop reads ---------------------------------------------------------------------------------


def test_the_answer_names_the_shop_where_there_are_several(bazaar: Bazaar, db: DbSession) -> None:
    me = uuid.UUID(bazaar.a.get("/me").json()["id"])
    db.add(SellerMember(seller_id=uuid.UUID(bazaar.b_id), user_id=me, role="manager"))
    db.commit()
    _picture("one")
    asked = _pass_on(PHONE, photo="one", channel=-1, post=1)
    (press,) = [
        row[0]["callback_data"]
        for row in asked["reply_markup"]["inline_keyboard"]
        if row[0]["text"] == "Beta"
    ]
    telegram.press(OWNER_TG, press)
    (told,) = _arrive(db)
    assert "For the shop Beta." in render_telegram("seller.posts_brought", told, "en")
    assert "ለሱቅ Beta።" in render_telegram("seller.posts_brought", told, "am")


def test_more_choices_than_a_product_has_are_said_and_not_cut_off(
    bazaar: Bazaar, db: DbSession
) -> None:
    _picture("one")
    words = "የሴቶች ጫማ\nSize 36-46\nቀለም: ጥቁር, ነጭ, ቀይ, ሰማያዊ, ቡናማ, ሮዝ\nዋጋ 2,300 ብር"
    _pass_on(words, photo="one")
    _arrive(db)
    _for_all(bazaar, pieces=2)
    (draft,) = _page(bazaar.a, bazaar.a_id)["drafts"]
    assert (len(draft["sizes"]), len(draft["colours"])) == (11, 6)
    path = f"/seller/{bazaar.a_id}/posts/{draft['id']}"
    named = bazaar.a.patch(path, json={"category_id": bazaar.catalog["phones"]})
    assert named.json()["missing"] == ["choices_too_many"]
    less = bazaar.a.patch(path, json={"colours": draft["colours"][:5]})
    assert less.json()["missing"] == []
    assert _put_up(bazaar, db) == {"up": 1, "need": 0}


def test_like_new_is_not_sold_as_new(bazaar: Bazaar, db: DbSession) -> None:
    _picture("one")
    _pass_on("iPhone 11 128GB like new, battery 84%\n32,000 birr", photo="one")
    _arrive(db)
    _for_all(bazaar, condition="new")
    (draft,) = _page(bazaar.a, bazaar.a_id)["drafts"]
    assert draft["condition"] == "used"


def test_what_is_left_out_of_the_words_is_said(bazaar: Bazaar, db: DbSession) -> None:
    lines = ("ዋስትና 1 ዓመት", "Charger is not included")
    for n in range(4):
        _picture(f"k{n}")
        words = f"Nokia 10{n}\n{lines[0]}\n{lines[1]}\nዋጋ 1,5{n}0 ብር"
        _pass_on(words, photo=f"k{n}", post=n + 1)
    _arrive(db)
    for one in _page(bazaar.a, bazaar.a_id)["drafts"]:
        assert all(line in one["description"] or line in one["left_out"] for line in lines)


# -- the second look ------------------------------------------------------------------------------------


def test_hidden_first_and_openly_later_is_one(bazaar: Bazaar, db: DbSession) -> None:
    _connect(db, bazaar.b, OTHER_TG)
    _picture("one")
    _pass_on(PHONE, photo="one", post=1)
    _arrive(db)
    _pass_on(PHONE, photo="one", channel=None, tg=OTHER_TG)
    assert _arrive(db)[0]["drafts"] == 1
    _pass_on(PHONE, photo="one", post=1, tg=OTHER_TG)
    assert _arrive(db)[0]["again"] == 1


def test_a_channel_of_ones_own_in_between_changes_nothing(bazaar: Bazaar, db: DbSession) -> None:
    """Passed into another channel with the name hidden, and from there openly: the photo says whose it is,
    and what staff look at, or have decided, holds."""
    _connect(db, bazaar.b, OTHER_TG)
    _picture("one")
    _pass_on(PHONE, photo="one", post=1)
    _arrive(db)
    _pass_on(PHONE, photo="one", post=1, tg=OTHER_TG)
    _arrive(db)
    (old,) = _page(bazaar.b, bazaar.b_id)["drafts"]
    bazaar.b.post(f"/seller/{bazaar.b_id}/posts/throw-away", json={"ids": [old["id"]]})
    _pass_on(PHONE, photo="one", post=5, channel=-100777, tg=OTHER_TG)
    _arrive(db)
    assert "channel_held" in _page(bazaar.b, bazaar.b_id)["drafts"][0]["missing"]


def test_two_honest_resellers_with_one_suppliers_picture(bazaar: Bazaar, db: DbSession) -> None:
    """Each brings its own channel, and the picture in both is the supplier's: nobody waits."""
    _connect(db, bazaar.b, OTHER_TG)
    _picture("one")
    _picture("two")
    _pass_on(PHONE, photo="one", post=1)
    _pass_on("Samsung Galaxy A16\nዋጋ 11,600 ብር", photo="two", post=2)
    _arrive(db)
    _pass_on(PHONE, photo="one", post=7, channel=-100555, title="Hawi", tg=OTHER_TG)
    _arrive(db)
    for shop, seller_id in ((bazaar.a, bazaar.a_id), (bazaar.b, bazaar.b_id)):
        page = _page(shop, seller_id)
        assert page["held_channels"] == []
        assert all(one["missing"] == [] for one in page["drafts"])


def test_a_picture_without_a_channel_lets_only_who_brought_it_wait(
    bazaar: Bazaar, db: DbSession
) -> None:
    _connect(db, bazaar.b, OTHER_TG)
    _picture("one")
    _pass_on(PHONE, photo="one", post=1)
    _arrive(db)
    _pass_on(PHONE, photo="one", channel=None, tg=OTHER_TG)
    _arrive(db)
    assert _page(bazaar.a, bazaar.a_id)["held_channels"] == []
    other = _page(bazaar.b, bazaar.b_id)
    assert other["held_channels"] == ["Abol"]
    assert other["drafts"][0]["missing"] == ["channel_held"]


def test_a_photo_first_and_then_with_its_words(bazaar: Bazaar, db: DbSession) -> None:
    _picture("one")
    _pass_on(photo="one", channel=None)
    _arrive(db)
    _pass_on(PHONE, photo="one", channel=None)
    _arrive(db)
    (draft,) = _page(bazaar.a, bazaar.a_id)["drafts"]
    assert (draft["title"], draft["price_santim"]) == ("Samsung Galaxy A15", 1_250_000)
    assert len(draft["photos"]) == 1


def test_one_photo_for_two_goods_makes_two(bazaar: Bazaar, db: DbSession) -> None:
    _picture("one")
    both = ("የወንዶች ቦርሳ ትልቅ\nዋጋ 2,300 ብር", "የወንዶች ቦርሳ ትንሽ\nዋጋ 1,900 ብር")
    _pass_on(both[0], photo="one", channel=None)
    _arrive(db)
    _for_all(bazaar)
    _put_up(bazaar, db)
    for words, drafts_, again in ((both[1], 1, 0), (both[1], 0, 1), (both[0], 0, 1)):
        _pass_on(words, photo="one", channel=None)
        told = _arrive(db)[0]
        assert (told["drafts"], told["again"]) == (drafts_, again)


def test_goods_that_staff_allow_late_are_still_there(bazaar: Bazaar, db: DbSession) -> None:
    _connect(db, bazaar.b, OTHER_TG)
    _picture("one")
    for telegram_id in (OWNER_TG, OTHER_TG):
        _pass_on(PHONE, photo="one", post=1, tg=telegram_id)
        _arrive(db)
    long_ago = datetime.now(UTC) - timedelta(days=35)
    db.execute(update(BroughtPost).values(touched_at=long_ago))
    db.commit()
    assert drafts.prune(db, datetime.now(UTC)) == 0
    path = f"/admin/brought-channels/{CHANNEL}/{bazaar.a_id}"
    allowed = bazaar.staff.post(path, json={"allow": True, "note": "Asked by telephone."})
    assert allowed.status_code == 200
    assert drafts.prune(db, datetime.now(UTC)) == 0


def test_a_photo_that_comes_while_its_draft_goes_leaves_no_file(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    _picture("one")
    _pass_on(PHONE, photo="one", post=1)
    arriving.sort_out(db, _later())
    db.commit()
    post_id = db.scalars(select(BroughtPost.id)).one()
    db.rollback()
    kept: list[str] = []
    store = type(get_private_storage())
    real = store.put

    def put(self: Any, key: str, *args: Any, **more: Any) -> Any:
        kept.append(key)
        return real(self, key, *args, **more)

    monkeypatch.setattr(store, "put", put)
    path = f"/seller/{bazaar.a_id}/posts/throw-away"
    with session_scope() as worker:
        assert photos.fetch(worker, _later()) == 1
        beside = threading.Thread(target=lambda: bazaar.a.post(path, json={"ids": [str(post_id)]}))
        beside.start()
        time.sleep(1)
    beside.join()
    run_once()
    assert kept
    for key in kept:
        with pytest.raises(LookupError):
            get_private_storage().get(key)


def test_a_late_photo_joins_what_is_on_its_way_up(bazaar: Bazaar, db: DbSession) -> None:
    _picture("one")
    _picture("two")
    _pass_on(PHONE, photo="one", album="g", post=1)
    _arrive(db)
    _for_all(bazaar)
    bazaar.a.post(f"/seller/{bazaar.a_id}/posts/put-up", json={})
    _pass_on(photo="two", album="g", post=2)
    _arrive(db)
    assert db.scalar(select(func.count()).select_from(BroughtPhoto)) == 2


def test_a_question_that_stops_nothing_is_not_counted_as_missing(
    bazaar: Bazaar, db: DbSession
) -> None:
    """The last check (D-212): the bot said "needs something", and the page that it is complete."""
    _picture("one")
    _pass_on("Samsung Galaxy A15\nአረንጓዴ እና ቢጫ\nprice 1,800 birr\nnew", photo="one", post=1)
    told = _arrive(db)[0]
    page = _page(bazaar.a, bazaar.a_id)
    assert (told["ready"], told["need"]) == (1, 0)
    assert page["drafts"][0]["missing"] == []
