"""D-214: the page with the drafts fetches a photo in the moment in which its draft becomes a product. It was
told that it may not see it (403), which a browser writes down as a fault; it is not there any more."""

from __future__ import annotations

from sqlalchemy.orm import Session as DbSession

from tests.api import test_d210_posts_become_goods as posts
from tests.api.test_d210_posts_become_goods import bazaar  # noqa: F401 (a fixture)
from tests.bazaar import Bazaar
from tests.conftest import error_code


def test_a_photo_of_a_draft_that_went_up_meanwhile_is_gone_and_not_refused(
    bazaar: Bazaar,  # noqa: F811
    db: DbSession,
) -> None:
    posts._picture("one")
    posts._pass_on(posts.PHONE, photo="one")
    posts._arrive(db)
    posts._for_all(bazaar)
    (draft,) = posts._page(bazaar.a, bazaar.a_id)["drafts"]
    url = draft["photos"][0]["url"].removeprefix("/api/v1")
    assert bazaar.a.get(url).status_code == 200
    assert posts._put_up(bazaar, db) == {"up": 1, "need": 0}
    answer = bazaar.a.get(url)
    assert (answer.status_code, error_code(answer)) == (404, "photo_not_found")
    # Another person's link, or one that was changed, is refused as before.
    assert error_code(bazaar.b.get(url)) == "photo_link_invalid"
    assert error_code(bazaar.a.get(url[:-3] + "abc")) == "photo_link_invalid"
