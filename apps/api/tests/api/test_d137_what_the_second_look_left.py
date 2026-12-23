"""What the second look left (D-137).

* The public copies of a picture that was taken down leave the public store: of
  one picture, of a listing while staff have it down, of a logo. The private
  original stays, and the copies come back with the listing.
* Letters that nobody can see hide no banned word.
* The record of actions keeps the old and the new words of a listing.
* The zero character in an address is "not found" or "not valid".
* Staff are told when taking a Telegram account off is stuck.

Every test here fails on the code before D-137.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from sqlalchemy import Engine, delete, select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole, TelegramRemoval, User
from markx.audit.models import AuditLog
from markx.backup.references import file_references
from markx.catalog.models import Product, ProductImage
from markx.core.config import get_config
from markx.core.storage import (
    StorageUnavailable,
    get_private_storage,
    get_public_storage,
    sniff_image_type,
)
from markx.images import copies
from markx.images import service as images
from markx.main import app
from markx.notifications.models import Outbox
from markx.offers.models import Offer
from markx.ops import checks
from markx.search.service import TOPIC_REBUILD
from markx.sellers.models import SellerMember, Store
from markx.worker.runner import run_once
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import (
    image_bytes,
    make_buyer,
    make_listing,
    render_product_pictures,
    staff_client,
)

NO_JOBS = ()


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _worker(now: datetime | None = None) -> None:
    run_once(now or datetime.now(UTC), jobs=NO_JOBS)


def _pictures(db: DbSession, product_id: str) -> list[ProductImage]:
    db.rollback()
    return list(
        db.scalars(
            select(ProductImage)
            .where(ProductImage.product_id == uuid.UUID(product_id))
            .order_by(ProductImage.id)
            .execution_options(populate_existing=True)
        )
    )


def _public(image: ProductImage) -> list[bytes | None]:
    """What the public store gives anybody who has the exact address."""
    store = get_public_storage()
    return [
        store.get(key) if store.exists(key) else None
        for key in (images.thumb_key(image), images.main_key(image))
    ]


def _original(image: ProductImage) -> bytes:
    assert image.source_key is not None
    return get_private_storage().get(image.source_key)


# == pictures that were taken down =========================================================


def test_a_picture_that_staff_or_the_shop_take_down_leaves_the_public_store(
    bazaar: Bazaar, db: DbSession
) -> None:
    listing = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], photos=3)
    first, second, third = _pictures(db, listing["product_id"])
    assert None not in [*_public(first), *_public(second), *_public(third)]
    address = f"/media/{images.main_key(second)}"
    assert ApiClient().get(address).status_code == 200
    originals = [_original(first), _original(second)]

    by_shop = f"/seller/{bazaar.a_id}/listings/{listing['product_id']}/photos/{first.id}/remove"
    assert bazaar.a.post(by_shop).status_code == 200
    by_staff = f"/admin/catalog/images/{second.id}/remove"
    assert bazaar.staff.post(by_staff, json={"reason": "Somebody's face"}).status_code == 200
    _worker()

    first, second, third = _pictures(db, listing["product_id"])
    assert _public(first) == _public(second) == [None, None]
    assert ApiClient().get(address).status_code == 404
    assert None not in _public(third)  # nobody took this one down
    assert first.public_copies_removed_at is not None
    assert third.public_copies_removed_at is None
    # Nothing is lost: the original, the row, who did it and why.
    assert [_original(first), _original(second)] == originals
    assert (second.status, second.removed_reason) == ("removed", "Somebody's face")


def test_a_shops_own_photo_of_a_shared_product_leaves_it_too(bazaar: Bazaar, db: DbSession) -> None:
    product_id = str(bazaar.product["id"])
    added = bazaar.a.post(
        f"/seller/{bazaar.a_id}/products/{product_id}/photos",
        files={"file": ("p.png", image_bytes(), "image/png")},
    )
    assert added.status_code == 202, added.text
    render_product_pictures(product_id)
    mine = next(i for i in _pictures(db, product_id) if i.seller_id is not None)
    assert None not in _public(mine)
    withdrawn = bazaar.a.post(f"/seller/{bazaar.a_id}/photos/{mine.id}/withdraw")
    assert withdrawn.status_code == 200
    _worker()
    catalogue, mine = sorted(_pictures(db, product_id), key=lambda i: i.seller_id is not None)
    assert _public(mine) == [None, None]
    assert None not in _public(catalogue)


def test_no_photo_of_a_listing_is_public_while_staff_have_it_down_and_all_come_back(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    listing = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], photos=2)
    other = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], title_en="Scarf")
    before = [_public(image) for image in _pictures(db, listing["product_id"])]
    assert None not in before[0] + before[1]
    offer = f"/admin/offers/{listing['offer_id']}"
    assert bazaar.staff.post(f"{offer}/remove", json={"reason": "A copy"}).status_code == 200
    _worker()
    down = _pictures(db, listing["product_id"])
    assert [_public(image) for image in down] == [[None, None], [None, None]]
    assert [image.status for image in down] == ["ready", "ready"]  # no picture was taken down
    assert None not in _public(_pictures(db, other["product_id"])[0])

    # Its shop and the staff still see it, through a link of their own.
    detail = f"/seller/{bazaar.a_id}/listings/{listing['product_id']}"
    of_shop = bazaar.a.get(detail).json()["photos"][0]["thumb_url"]
    of_staff = bazaar.staff.get(f"/admin/catalog/products/{listing['product_id']}/images").json()[
        0
    ]["main_url"]
    for client, link in ((bazaar.a, of_shop), (bazaar.staff, of_staff)):
        seen = client.http.get(link)
        assert seen.status_code == 200, link
        assert seen.content == _original(down[0])
        assert seen.headers["cache-control"] == "private, no-store"
    for client, page in (
        (bazaar.a, f"/seller/{bazaar.a_id}/listings"), (bazaar.staff, "/admin/offers/listings"),
    ):  # fmt: skip
        rows = {row["product_id"]: row["thumb_url"] for row in client.get(page).json()}
        assert client.http.get(rows[listing["product_id"]]).status_code == 200
        assert rows[other["product_id"]].startswith("/api/v1/media/")
    # Nobody else does, whoever sent them the link, and it does not last.
    buyer, _ = make_buyer("0911000777", bazaar.area_id)
    for client, link in ((buyer, of_shop), (bazaar.b, of_shop), (bazaar.a, of_staff)):
        refused = client.http.get(link)
        assert (refused.status_code, error_code(refused)) == (403, "photo_link_invalid")
    assert ApiClient().http.get(of_shop).status_code == 401
    late = of_shop.replace("expires=", "expires=1")
    assert bazaar.a.http.get(late).status_code == 403
    owner = uuid.UUID(bazaar.a.get("/me").json()["id"])
    other_shop = uuid.UUID(bazaar.b.get("/me").json()["id"])
    support = staff_client(db, "0911000301", StaffRole.SUPPORT)
    viewer = uuid.UUID(support.get("/me").json()["id"])
    a_link = images.taken_down_url
    assert bazaar.a.http.get(a_link(down[0], owner)).status_code == 200
    # Another shop, with a link made for it; a picture that was taken down itself;
    # staff who do not look after listings; one who left the team; ten minutes later.
    assert bazaar.b.http.get(a_link(down[0], other_shop)).status_code == 403
    db.execute(update(ProductImage).where(ProductImage.id == down[1].id)
               .values(status="removed", removed_at=datetime.now(UTC), removed_reason="x"))  # fmt: skip
    db.commit()
    assert bazaar.a.http.get(a_link(down[1], owner)).status_code == 403
    db.execute(update(ProductImage).where(ProductImage.id == down[1].id)
               .values(status="ready", removed_at=None, removed_reason=None))  # fmt: skip
    db.commit()
    assert support.http.get(a_link(down[0], viewer)).status_code == 403
    db.execute(update(SellerMember).where(SellerMember.user_id == owner).values(is_active=False))
    db.commit()
    assert bazaar.a.http.get(a_link(down[0], owner)).status_code == 403
    db.execute(update(SellerMember).where(SellerMember.user_id == owner).values(is_active=True))
    db.commit()
    with monkeypatch.context() as patch:
        patch.setattr(images, "_now", lambda: datetime.now(UTC) - timedelta(minutes=6))
        old = a_link(down[0], owner)
    assert bazaar.a.http.get(old).status_code == 403

    lifted = bazaar.staff.post(f"{offer}/restore", json={"reason": "It is their own work"})
    assert lifted.status_code == 200, lifted.text
    _worker()
    back = _pictures(db, listing["product_id"])
    assert [_public(image) for image in back] == before
    assert [image.public_copies_removed_at for image in back] == [None, None]


def test_a_listing_that_staff_archive_has_no_public_photo_and_one_its_shop_ends_keeps_them(
    bazaar: Bazaar, db: DbSession
) -> None:
    by_staff = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"])
    by_shop = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], title_en="Scarf")
    archived = bazaar.staff.post(
        f"/admin/catalog/products/{by_staff['product_id']}/archive", json={"note": "Not allowed"}
    )
    assert archived.status_code == 200, archived.text
    ended = bazaar.a.post(f"/seller/{bazaar.a_id}/listings/{by_shop['product_id']}/end")
    assert ended.status_code == 200, ended.text
    _worker()
    assert _public(_pictures(db, by_staff["product_id"])[0]) == [None, None]
    # What people bought there stays on their orders with its photo.
    assert None not in _public(_pictures(db, by_shop["product_id"])[0])


def test_staff_archive_a_listing_that_its_shop_had_ended(bazaar: Bazaar, db: DbSession) -> None:
    listing = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"])
    product = f"/admin/catalog/products/{listing['product_id']}/archive"
    ended = bazaar.a.post(f"/seller/{bazaar.a_id}/listings/{listing['product_id']}/end")
    assert ended.status_code == 200
    assert bazaar.staff.post(product, json={"note": "Not allowed"}).status_code == 200
    _worker()
    assert _public(_pictures(db, listing["product_id"])[0]) == [None, None]


@pytest.mark.parametrize("then", ["lifted", "left"])
def test_a_pass_that_ended_halfway_is_put_right_whatever_staff_decide_then(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch, then: str
) -> None:
    listing = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"])
    offer = f"/admin/offers/{listing['offer_id']}"
    before = _public(_pictures(db, listing["product_id"])[0])
    now = datetime.now(UTC)
    store = type(get_public_storage())

    def halfway(what: str) -> None:
        """The store fails at the second of the two files."""
        real, calls = getattr(store, what), []

        def once(self: Any, *args: Any) -> None:
            calls.append(args)
            if self.name == "public" and len(calls) > 1:
                raise StorageUnavailable("halfway")
            real(self, *args)

        with monkeypatch.context() as patch:
            patch.setattr(store, what, once)
            _worker()
        assert len(calls) == 2

    # The takedown gets halfway: the row says so already, so that no page shows it
    # and no backup looks for it.
    assert bazaar.staff.post(f"{offer}/remove", json={"reason": "A copy"}).status_code == 200
    halfway("delete")
    (image,) = _pictures(db, listing["product_id"])
    assert (_public(image)[0], _public(image)[1] is None) == (None, False)
    assert image.public_copies_removed_at is not None
    if then == "lifted":
        assert bazaar.staff.post(f"{offer}/restore", json={"reason": "Theirs"}).status_code == 200
        _worker()
        (image,) = _pictures(db, listing["product_id"])
        assert (_public(image), image.public_copies_removed_at) == (before, None)
        return
    _worker(now + timedelta(minutes=2))
    assert _public(_pictures(db, listing["product_id"])[0]) == [None, None]
    # The way back gets halfway, and staff take it down again.
    assert bazaar.staff.post(f"{offer}/restore", json={"reason": "Theirs"}).status_code == 200
    halfway("put")
    assert _public(_pictures(db, listing["product_id"])[0]) == [before[0], None]
    assert bazaar.staff.post(f"{offer}/remove", json={"reason": "Not theirs"}).status_code == 200
    _worker()
    assert _public(_pictures(db, listing["product_id"])[0]) == [None, None]


def test_a_copy_the_store_would_not_remove_for_hours_goes_with_the_next_daily_look(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    listing = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"])
    offer = f"/admin/offers/{listing['offer_id']}"
    assert bazaar.staff.post(f"{offer}/remove", json={"reason": "A copy"}).status_code == 200
    now = datetime.now(UTC)

    def refuse(self: Any, key: str) -> None:
        raise StorageUnavailable("refused")

    with monkeypatch.context() as patch:
        patch.setattr(type(get_public_storage()), "delete", refuse)
        for hour in range(12):
            _worker(now + timedelta(hours=hour))
    row = db.scalars(select(Outbox).where(Outbox.status == "failed")).one()
    assert row.topic == copies.TOPIC_COPIES
    assert None not in _public(_pictures(db, listing["product_id"])[0])
    assert copies.sweep(db, now) == 1
    db.commit()
    _worker()
    assert _public(_pictures(db, listing["product_id"])[0]) == [None, None]
    assert copies.sweep(db, now) == 0


def test_a_product_is_shown_again_only_with_its_photos_and_found_again_with_them(
    bazaar: Bazaar, db: DbSession
) -> None:
    listing = make_listing(
        bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], title_en="Hand made olive bowl"
    )
    page = f"/catalog/products/{listing['slug']}"
    without = "/admin/catalog/products?missing_photo=true"
    offer = f"/admin/offers/{listing['offer_id']}"
    assert bazaar.staff.post(f"{offer}/remove", json={"reason": "A copy"}).status_code == 200
    _worker()
    # It has a photo: staff are not told that one is missing.
    assert bazaar.staff.get(without).json() == []
    assert bazaar.staff.post(f"{offer}/restore", json={"reason": "Theirs"}).status_code == 200
    assert ApiClient().get(page).status_code == 404  # a buyer always sees a photo (D-113)
    db.execute(delete(Outbox).where(Outbox.topic == TOPIC_REBUILD))
    db.commit()
    _worker()
    assert ApiClient().get(page).status_code == 200
    # Nothing else changed: the copies themselves bring it back into the search.
    rebuilt = db.scalars(select(Outbox).where(Outbox.topic == TOPIC_REBUILD)).all()
    assert listing["product_id"] in str([row.payload for row in rebuilt])


def test_a_photo_that_is_ready_only_after_the_takedown_never_becomes_public(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    listing = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"])
    photo = bazaar.a.post(
        f"/seller/{bazaar.a_id}/listings/{listing['product_id']}/photos",
        files={"file": ("p.png", image_bytes(), "image/png")},
    )
    assert photo.status_code == 202, photo.text
    down = bazaar.staff.post(
        f"/admin/offers/{listing['offer_id']}/remove", json={"reason": "A copy"}
    )
    assert down.status_code == 200
    written: list[str] = []
    store, real = type(get_public_storage()), type(get_public_storage()).put

    def put(self: Any, key: str, *args: Any) -> None:
        written.append(f"{self.name}:{key}")
        real(self, key, *args)

    monkeypatch.setattr(store, "put", put)
    _worker()
    assert not [one for one in written if one.startswith("public:")]  # not for a moment
    late = next(i for i in _pictures(db, listing["product_id"]) if str(i.id) == photo.json()["id"])
    assert (late.status, _public(late)) == ("ready", [None, None])


def test_a_shops_real_photos_go_with_its_offer_of_a_shared_product(
    bazaar: Bazaar, db: DbSession
) -> None:
    product_id = str(bazaar.product["id"])
    path = f"/seller/{bazaar.a_id}/products/{product_id}/photos"
    photo = {"file": ("p.png", image_bytes(), "image/png")}
    assert bazaar.a.post(path, files=photo).status_code == 202
    render_product_pictures(product_id)
    page = f"/catalog/products/{bazaar.product['slug']}/images"
    assert len(ApiClient().get(page).json()["real_photos"]) == 1
    offer = f"/admin/offers/{bazaar.a128['id']}"
    assert bazaar.staff.post(f"{offer}/remove", json={"reason": "Not theirs"}).status_code == 200
    # Gone from the page at once, and from the store with the worker's next pass.
    assert ApiClient().get(page).json()["real_photos"] == []
    _worker()
    mine = next(i for i in _pictures(db, product_id) if i.seller_id is not None)
    assert _public(mine) == [None, None]
    # The shop sells another version of it still, and adds no photo meanwhile.
    refused = bazaar.a.post(path, files=photo)
    assert (refused.status_code, error_code(refused)) == (409, "offer_removed_by_staff")
    assert len(ApiClient().get(page).json()["catalogue"]) == 1  # MarkX's own picture stays
    assert bazaar.staff.post(f"{offer}/restore", json={"reason": "It was"}).status_code == 200
    _worker()
    (real,) = ApiClient().get(page).json()["real_photos"]
    assert ApiClient().http.get(real["thumb_url"]).status_code == 200


def test_a_logo_that_is_replaced_or_taken_down_goes_to_the_private_store(
    bazaar: Bazaar, db: DbSession
) -> None:
    path = f"/seller/{bazaar.a_id}/store/logo"

    def upload(size: tuple[int, int]) -> str:
        sent = bazaar.a.post(path, files={"file": ("l.png", image_bytes(size=size), "image/png")})
        assert sent.status_code == 200, sent.text
        db.rollback()
        key = db.scalar(select(Store.logo_key).where(Store.seller_id == uuid.UUID(bazaar.a_id)))
        assert key is not None
        return f"{key}-256.webp"

    first, second = upload((64, 64)), upload((80, 40))
    public, private = get_public_storage(), get_private_storage()
    bytes_of = {file: public.get(file) for file in (first, second)}
    _worker()
    assert not public.exists(first)
    assert public.get(second) == bytes_of[second]
    assert private.get(f"logos-taken-down/{first}") == bytes_of[first]
    assert bazaar.a.delete(path).status_code == 200
    _worker()
    assert not public.exists(second)
    assert private.get(f"logos-taken-down/{second}") == bytes_of[second]


def test_a_copy_is_removed_only_while_the_original_is_there_and_no_backup_is_being_made(
    bazaar: Bazaar, db: DbSession
) -> None:
    listing = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], photos=2)
    first, _ = _pictures(db, listing["product_id"])
    by_shop = f"/seller/{bazaar.a_id}/listings/{listing['product_id']}/photos/{first.id}/remove"
    assert bazaar.a.post(by_shop).status_code == 200
    now = datetime.now(UTC)

    def said() -> str:
        db.rollback()
        row = db.scalars(
            select(Outbox).where(Outbox.topic == copies.TOPIC_COPIES).order_by(Outbox.id.desc())
        ).first()
        assert row is not None
        return f"{row.status} {row.attempts} {row.last_error}"

    # However long the backup takes, it waits and is not given up.
    with _a_backup():
        for hour in range(12):
            _worker(now + timedelta(hours=hour))
    assert None not in _public(first)
    assert said() == "pending 0 None"
    now += timedelta(hours=12)

    # The original is not there: what is public stays, and staff hear of it.
    assert first.source_key is not None
    original = _original(first)
    get_private_storage().delete(first.source_key)
    _worker(now + timedelta(minutes=1))
    assert None not in _public(first)
    assert "no private original" in said()

    get_private_storage().put(first.source_key, original, sniff_image_type(original) or "")
    _worker(now + timedelta(minutes=5))
    assert _public(_pictures(db, listing["product_id"])[0]) == [None, None]


@contextmanager
def _a_backup() -> Iterator[None]:
    """The lock as a backup holds it (`markx/backup/runner.py`)."""
    url = get_config().database_url.replace("+psycopg", "")
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("select pg_advisory_lock(%s)", (copies.COPIES_LOCK,))
        yield


def test_the_daily_look_finds_listings_and_logos_from_before_and_brings_copies_back(
    bazaar: Bazaar, db: DbSession
) -> None:
    held, archived, live = (
        make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], title_en=title)
        for title in ("Gabi", "Scarf", "Bowl")
    )
    assert (
        bazaar.staff.post(
            f"/admin/catalog/products/{archived['product_id']}/archive", json={"note": "No"}
        ).status_code
        == 200
    )
    logo = f"/seller/{bazaar.a_id}/store/logo"
    keys = []
    for size in ((64, 64), (80, 40)):
        sent = bazaar.a.post(logo, files={"file": ("l.png", image_bytes(size=size), "image/png")})
        keys.append(str(sent.json()["logo_url"]).removeprefix("/api/v1/media/"))
    (bowl,) = _pictures(db, live["product_id"])
    # As the code before D-137 left all of it: nothing queued, and no column set.
    now = datetime.now(UTC)
    db.execute(update(Offer).where(Offer.id == uuid.UUID(held["offer_id"]))
               .values(status="removed", removed_by_staff_at=now))  # fmt: skip
    db.execute(update(Product).values(archived_by_staff_at=None))
    db.execute(delete(Outbox).where(Outbox.topic == copies.TOPIC_COPIES))
    # One whose copies are out although it is live again.
    for key in (images.thumb_key(bowl), images.main_key(bowl)):
        get_public_storage().delete(key)
    db.execute(update(ProductImage).where(ProductImage.id == bowl.id)
               .values(public_copies_removed_at=now))  # fmt: skip
    db.commit()
    assert copies.sweep(db, now) == 4
    db.commit()
    _worker()
    assert _public(_pictures(db, held["product_id"])[0]) == [None, None]
    assert _public(_pictures(db, archived["product_id"])[0]) == [None, None]
    assert None not in _public(_pictures(db, live["product_id"])[0])
    assert [get_public_storage().exists(key) for key in keys] == [False, True]
    assert copies.sweep(db, now) == 0
    # A message about a logo that a shop shows does nothing to it.
    copies.queue_logo(db, keys[1].removesuffix("-256.webp"))
    db.commit()
    _worker()
    assert get_public_storage().exists(keys[1])


def test_the_daily_look_finds_what_was_taken_down_before_and_does_nothing_twice(
    bazaar: Bazaar, db: DbSession
) -> None:
    listing = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], photos=2)
    first, _ = _pictures(db, listing["product_id"])
    # As the code before D-137 left it: the row says so, and nothing was queued.
    db.execute(
        update(ProductImage)
        .where(ProductImage.id == first.id)
        .values(status="removed", removed_at=datetime.now(UTC), removed_reason="old")
    )
    db.commit()
    assert None not in _public(first)
    assert copies.sweep(db, datetime.now(UTC)) == 1
    db.commit()
    _worker()
    assert _public(_pictures(db, listing["product_id"])[0]) == [None, None]
    assert copies.sweep(db, datetime.now(UTC)) == 0


def test_a_set_from_before_names_all_public_copies(bazaar: Bazaar, migrator_engine: Engine) -> None:
    """Its database has no such column yet: every copy was there."""
    down = bazaar.staff.get(f"/admin/catalog/products/{bazaar.product['id']}/images").json()[0]
    reason = {"reason": "Somebody's face"}
    assert bazaar.staff.post(f"/admin/catalog/images/{down['id']}/remove", json=reason).is_success
    _worker()

    def public(connection: Any) -> int:
        return sum(1 for ref in file_references(connection) if ref.store == "public")

    with migrator_engine.connect() as connection:
        raw: Any = connection.connection.driver_connection
        assert public(raw) == 0
        raw.execute("alter table product_images drop column public_copies_removed_at")
        assert public(raw) == 2
        raw.rollback()


# == a banned word ==========================================================================

UNSEEN = {
    "zero-width space": "​",
    "zero-width joiner": "‍",
    "soft hyphen": "­",
    "word joiner": "⁠",
    "byte order mark": "﻿",
    "direction mark": "‮",
    "Hangul filler": "ㅤ",
    "variation selector": "️",
    "grapheme joiner": "͏",
    "control character": "\x1f",
    "a place kept free": "\u2065",
    "another": "\ufff0",
    "a third": "\U000e0002",
}


@pytest.mark.parametrize("letter", UNSEEN.values(), ids=UNSEEN)
def test_letters_nobody_can_see_hide_no_banned_word(
    bazaar: Bazaar, db: DbSession, letter: str
) -> None:
    for term in ("pistol", "ሽጉጥ", "cracked software"):
        added = bazaar.staff.post(
            "/admin/catalog/restricted-terms", json={"term": term, "reason": "Never sold"}
        )
        assert added.status_code == 201, added.text
    listing = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"])
    path = f"/seller/{bazaar.a_id}/listings/{listing['product_id']}"
    hidden = [
        {"title_en": f"Pis{letter}tol, almost new"},
        {"title_en": f"New{letter}p{letter}istol{letter}for sale"},
        {"title_am": f"ሽጉ{letter}ጥ ለሽያጭ"},
        {"description_en": f"Office, cra{letter}cked{letter}software."},
    ]
    for words in hidden:
        refused = bazaar.a.patch(path, json=words)
        assert (refused.status_code, error_code(refused)) == (422, "restricted_goods"), words
    # A space that everybody sees still parts two words, and a longer word is another one.
    for fine in (f"A pis {letter}tol", f"Pistol{letter}s".replace("Pistol", "Epistol")):
        assert bazaar.a.patch(path, json={"title_en": fine}).status_code == 200, fine


# == the record of actions ====================================================================


def test_the_record_keeps_the_old_and_the_new_words_of_a_listing(
    bazaar: Bazaar, db: DbSession
) -> None:
    listing = make_listing(
        bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], title_en="Gabi", title_am="ጋቢ",
        description_en="Woven by hand", description_am="በእጅ የተሰራ",
    )  # fmt: skip
    changed = bazaar.staff.put(
        f"/admin/catalog/products/{listing['product_id']}/text",
        json={"name_en": "Cotton gabi", "name_am": "ጋቢ", "description_en": "Cotton",
              "description_am": "በእጅ የተሰራ"},
    )  # fmt: skip
    assert changed.status_code == 200, changed.text
    entry = db.scalars(
        select(AuditLog)
        .where(AuditLog.action == "product.update_text")
        .order_by(AuditLog.occurred_at.desc())
    ).first()
    assert entry is not None
    assert entry.actor_type == "staff"
    assert entry.before == {"name_en": "Gabi", "description_en": "Woven by hand"}
    assert entry.after == {"name_en": "Cotton gabi", "description_en": "Cotton"}


# == the zero character =======================================================================


def _routes_with_words() -> list[tuple[str, str]]:
    """Every address that takes a word, with its methods."""
    return [
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        if "{" in path
        for method in operations
    ]


def test_the_zero_character_in_an_address_is_never_a_server_error(bazaar: Bazaar) -> None:
    paths = _routes_with_words()
    assert len(paths) > 100
    for method, path in paths:
        address = re.sub(r"\{[^}]+\}", "a%00b", path)
        answer = bazaar.staff.http.request(method, address, headers={"X-MarkX-Client": "web"})
        assert (answer.status_code, error_code(answer)) == (404, "not_found"), (method, path)


@pytest.mark.parametrize(
    "address",
    [
        "/search?q=a%00b", "/search/suggest?q=%00", "/search?category=%00",
        "/catalog/products/x?lang=%00", "/me/orders?before=%00", "/admin/audit-log?action=a%00",
    ],
)  # fmt: skip
def test_the_zero_character_after_the_question_mark_is_not_valid(
    bazaar: Bazaar, address: str
) -> None:
    answer = bazaar.staff.get(address)
    assert (answer.status_code, error_code(answer)) == (422, "validation_failed")


def test_the_zero_character_in_what_is_sent_is_not_valid_either(bazaar: Bazaar) -> None:
    listing = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"])
    path = f"/seller/{bazaar.a_id}/listings/{listing['product_id']}"
    answer = bazaar.a.patch(path, json={"description_en": "a\x00b"})
    assert (answer.status_code, error_code(answer)) == (422, "validation_failed")
    assert bazaar.a.get(path).json()["description_en"] == listing["description_en"]


# == taking a Telegram account off ============================================================


def test_staff_are_told_when_taking_a_telegram_account_off_is_stuck(
    bazaar: Bazaar, db: DbSession
) -> None:
    now = datetime.now(UTC)
    owner = db.get(User, uuid.UUID(bazaar.a.get("/me").json()["id"]))
    assert owner is not None
    row = TelegramRemoval(
        user_id=owner.id, telegram_id=7_001, was_connected=True, route="email", status="waiting",
        asked_at=now, started_at=now, cuts_at=now + timedelta(days=7),
    )  # fmt: skip
    db.add(row)
    db.commit()

    def told(at: datetime) -> list[str]:
        return [finding.key for finding in checks.telegram_removals_stuck(db, at)]

    assert checks.telegram_removals_stuck in checks.WATCH
    assert told(now + timedelta(hours=2)) == []  # an email may take a while
    assert told(now + timedelta(hours=4)) == ["accounts.telegram_removals_stuck"]
    summary = checks.telegram_removals_stuck(db, now + timedelta(hours=4))[0].summary
    assert "7001" not in summary
    # Blocked: it waits for another reason. Once the email went out: for nothing.
    owner.status = "blocked"
    db.flush()
    assert told(now + timedelta(hours=4)) == []
    owner.status = "active"
    row.link_sent_at = now + timedelta(hours=4)
    db.flush()
    assert told(now + timedelta(hours=5)) == []
