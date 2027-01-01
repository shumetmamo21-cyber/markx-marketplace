"""An order's number that was given under another name works everywhere, for ever; and no shop takes a
name that this marketplace ever had (D-196)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from markx.core import brand, codes, settings_store
from markx.core.brand import A_BRAND_FIRST, EVER, NOW, Name
from markx.notifications import texts
from markx.notifications.models import Notification
from markx.ops import old_name
from markx.orders import service as orders
from markx.rules import service as rules
from markx.sellers.names import says_ours
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import application_body
from tests.money import complete_sale, say_where_shops_pay

ELSEWHEN = "QJ-7K3F9Q"  # letters that no name of ours ever had
HERE = f"{NOW.short}-7K3F9Q"


@pytest.fixture
def bazaar(db: Session) -> Bazaar:
    return Bazaar(db, stock=20)


def _numbered(monkeypatch: pytest.MonkeyPatch, *given: str) -> None:
    left = list(given)
    monkeypatch.setattr(orders, "new_order_code", lambda: left.pop(0))


def test_a_number_from_another_time_is_read_wherever_a_number_is(
    bazaar: Bazaar, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    say_where_shops_pay(db)
    monkeypatch.setattr(orders, "new_order_code", lambda: ELSEWHEN)
    part = complete_sale(bazaar, db)
    # The shop, and staff who type it into their search.
    assert bazaar.a.get(f"/seller/{bazaar.a_id}/orders/{part}").json()["order_code"] == ELSEWHEN
    found = bazaar.staff.get(f"/admin/orders/{ELSEWHEN}")
    assert found.status_code == 200, found.text
    assert found.json()["seller_orders"][0]["id"] == part
    assert bazaar.staff.get(f"/admin/orders/{ELSEWHEN.replace('-', '')}").json()["code"] == ELSEWHEN
    # The buyer's own page and messages.
    buyer = ApiClient()
    buyer.sign_in("0911555001")
    (mine,) = buyer.get("/me/orders").json()
    assert mine["code"] == ELSEWHEN
    assert ELSEWHEN in buyer.get("/me/notifications").text
    # What went out by Telegram, in both languages.
    told = db.scalars(select(Notification).where(Notification.params["order_code"].is_not(None)))
    news = {one.template: one.params for one in told}
    assert {"order.placed", "order.placed_for_seller"} <= news.keys(), news.keys()
    for template, params in news.items():
        for language in ("en", "am"):
            assert ELSEWHEN in str(texts.render_telegram(template, params, language)), template
    # The files of staff, and the line of a bill.
    today = datetime.now(timezone(timedelta(hours=3))).date().isoformat()
    for kind in ("seller-orders", "fees"):
        made = bazaar.staff.get(f"/admin/exports/{kind}?first_day={today}&last_day={today}")
        assert ELSEWHEN in made.text, kind


def test_the_database_takes_any_two_letters_and_nothing_else(db: Session) -> None:
    rule = db.scalar(
        text(
            "select pg_get_constraintdef(oid) from pg_constraint where conname = 'ck_orders_code_format'"
        )
    )
    assert rule is not None
    assert "[A-Z]{2}-" in rule
    assert "NOT VALID" not in rule
    for wrong in ("Q-7K3F9Q", "qj-7K3F9Q", "QJ7K3F9Q", "QJ-7K3F90"):
        assert not codes.is_order_code(wrong)
        assert not db.scalar(
            text("select :code ~ '^[A-Z]{2}-[34679ACDEFGHJKMNPQRTUVWXY]{6}$'"), {"code": wrong}
        )


def test_whoever_types_a_number_is_understood(monkeypatch: pytest.MonkeyPatch) -> None:
    before = Name("Jorv", "ጆቭ", "JV", "a")
    monkeypatch.setattr(codes, "EVER", (NOW, before))
    assert codes.order_codes_meant("jv 7k3f9q") == ["JV-7K3F9Q"]
    assert codes.order_codes_meant(f"{NOW.short}7K3F9Q") == [HERE]
    # Without its first letters it may be of either time, today's first.
    assert codes.order_codes_meant("7k3f9q") == [HERE, "JV-7K3F9Q"]
    # Six signs that begin like a short form are the number itself (they were refused before).
    begins = (
        f"{NOW.short}7K3F" if all(c in codes.ORDER_CODE_ALPHABET for c in NOW.short) else "ACDEFG"
    )
    assert codes.order_codes_meant(begins)[0] == f"{NOW.short}-{begins}"
    assert codes.order_codes_meant("QJ-7K3F9Q") == []
    assert codes.normalize_order_code("7k3f9q") == HERE


NAMES = (Name("Jorv", "ጆቭ", "JV", "a"), Name("Abuvo Telisk", "አቡቮ ተሊስክ", "AT", "an"),
         Name("Selamta", "ሰላምታ", "SL", "a"), Name("Ader Gebeya", "አደር ገበያ", "AG", "an"), *EVER)  # fmt: skip


@pytest.mark.parametrize(
    ("name", "ours"),
    [
        ("Jorv", True), ("The Jorv Shop", True), ("JorvShop", True), ("j o r v", True), ("የጆቭ ሱቅ", True),
        ("ጆቭን", True), ("Mejorvi Coffee", False), ("Jorvama", False), ("መጆቭ", False),
        ("Abuvo Telisk Official", True), ("abuvotelisk", True), ("የአቡቮ ተሊስክ ሱቅ", True),
        ("Abuvo Teliskpress", True), ("24Abuvo Telisk", True), ("A b u v o Telisk", True),
        ("Abuvo Trading", False), ("ተሊስክ ሱቅ", False), ("MarkX", True), ("LandmarkX", False),
        ("Selam Mobile", False),
        # Amharic has several letters for one sound.
        ("ሠላምታ ሱቅ", True), ("ዓደር ገበያ", True), ("ዐደር ገበያ", True), ("ሰላም ሱቅ", False),
    ],
)  # fmt: skip
def test_no_shop_has_a_name_of_ours_neither_todays_nor_an_earlier_one(
    name: str, ours: bool
) -> None:
    ever = (
        NAMES
        if any(one.latin == "MarkX" for one in NAMES)
        else (*NAMES, Name("MarkX", "ማርክኤክስ", "MX", "a"))
    )
    assert says_ours(name, ever) is ours


@pytest.mark.parametrize("ours", ["{name}", "{name}-official", "the-{name}"])
def test_nor_a_link_that_says_it(db: Session, bazaar: Bazaar, ours: str) -> None:
    settings_store.set_setting(db, "sellers.invite_only", False)
    db.commit()
    for one in EVER:
        slug = ours.format(name="-".join(one.latin.lower().split()))
        body = application_body(tin="0011111111", store_slug=slug, trade_name="Selam Mobile")
        answer = bazaar.buyer()[0].post("/seller/applications", json=body)
        assert error_code(answer) == "store_name_ours", slug


# -- what people typed, after a change of the name ------------------------------------------------


@pytest.fixture
def renamed_from_another(monkeypatch: pytest.MonkeyPatch) -> None:
    before = Name("Jorv", "ጆቭ", "JV", "a")
    monkeypatch.setattr(brand, "EARLIER", (before,))
    for module in (old_name, rules):
        monkeypatch.setattr(module, "EARLIER", (before,))


@pytest.mark.usefixtures("renamed_from_another")
@pytest.mark.parametrize("written_as", ["Jorv", None])  # None: before anybody noted it
def test_a_draft_of_a_rule_goes_out_with_todays_name(
    bazaar: Bazaar, db: Session, monkeypatch: pytest.MonkeyPatch, written_as: str | None
) -> None:
    page = "/admin/rules/returns"
    first = bazaar.staff.get(page).json()
    body = {
        "body_en": "# Returns\n\nA Jorv shop takes it back. Jorv's staff help. Write to @JorvHelpBot, "
        "help@Jorv.et or https://t.me/Jorv. Not JorvPress. By Jorv.",
        "body_am": "# መመለስ\n\nየጆቭ ሱቅ ይቀበላል። ጆቭን ይጠይቁ።",
        "revision": first["revision"],
    }
    monkeypatch.setattr(rules, "BRAND", written_as)
    kept = bazaar.staff.put(page, json=body)
    assert kept.status_code == 200, kept.text
    monkeypatch.setattr(rules, "BRAND", NOW.latin)
    now = bazaar.staff.get(page).json()
    assert (
        now["body_en"]
        # An address with the name in it stays: it would lead nowhere.
        == f"# Returns\n\n{A_BRAND_FIRST} shop takes it back. {NOW.latin}'s staff help. Write to "
        f"@JorvHelpBot, help@Jorv.et or https://t.me/Jorv. Not JorvPress. By {NOW.latin}."
    )
    done = bazaar.staff.post(
        f"{page}/publish",
        json={"revision": now["revision"], "holds_from": rules.today().isoformat()},
    )
    assert done.status_code == 200, done.text
    public = ApiClient().get("/rules/returns?lang=en").json()
    assert f"{A_BRAND_FIRST} shop takes it back" in str(public)
    assert now["body_am"] == f"# መመለስ\n\nየ{NOW.amharic} ሱቅ ይቀበላል። {NOW.amharic}ን ይጠይቁ።"


@pytest.mark.usefixtures("renamed_from_another")
def test_what_staff_write_since_the_new_name_stays_letter_for_letter(
    bazaar: Bazaar, db: Session
) -> None:
    page = "/admin/rules/privacy"
    body = {
        "body_en": f"# Privacy\n\n{NOW.latin} (formerly Jorv) keeps little.",
        "body_am": f"# ምስጢር\n\n{NOW.amharic} (የቀድሞው ጆቭ) ጥቂት ብቻ ይይዛል።",
        "revision": bazaar.staff.get(page).json()["revision"],
    }
    assert bazaar.staff.put(page, json=body).status_code == 200
    now = bazaar.staff.get(page).json()
    assert (now["body_en"], now["body_am"]) == (body["body_en"], body["body_am"])
    asked = {"revision": now["revision"], "holds_from": rules.today().isoformat()}
    assert bazaar.staff.post(f"{page}/publish", json=asked).status_code == 200
    assert "formerly Jorv" in str(ApiClient().get("/rules/privacy?lang=en").json())


def test_each_name_is_replaced_once_and_only_the_one_it_was_written_under(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    begins_like_ours = Name(NOW.latin[:4], NOW.amharic[:2], "JV", "a")
    first = Name("Jorv", "ጆቭ", "JW", "a")
    monkeypatch.setattr(brand, "EARLIER", (begins_like_ours, first))
    said = f"A {NOW.latin[:4]} shop (formerly Jorv). የ{NOW.amharic[:2]} ሱቅ"
    now = f"{A_BRAND_FIRST} shop (formerly Jorv). የ{NOW.amharic} ሱቅ"
    assert brand.renamed(said, NOW.latin[:4]) == now


def test_an_earlier_name_that_is_a_word_too_is_only_changed_where_it_stands_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = Name("Gebeya", "ገበያ", "GB", "a", common=("amharic",))
    monkeypatch.setattr(brand, "EARLIER", (before,))
    said = brand.renamed("የገበያ ሱቅ፣ በየገበያውና ገበያችን። ገበያን፣ ለገበያም", None)
    ours = NOW.amharic
    assert said == f"የ{ours} ሱቅ፣ በየገበያውና ገበያችን። {ours}ን፣ ለ{ours}ም"


@pytest.mark.usefixtures("renamed_from_another")
def test_whoever_runs_the_server_reads_where_the_old_name_still_stands(
    bazaar: Bazaar, db: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    assert list(old_name.places(db)) == []
    assert old_name.main() == 0
    assert "No earlier name" in capsys.readouterr().out  # and the launch says nothing of it
    settings_store.set_setting(db, "support.contact", "Telegram: @jorv_help")
    db.execute(
        text("update stores set name = :name where seller_id = :id"),
        {"name": f"{NOW.latin} Phones", "id": bazaar.a_id},
    )
    db.commit()
    found = [what for what, _ in old_name.places(db)]
    assert found == [
        "the setting support.contact",
        f"the shop “{NOW.latin} Phones” has the new name in its own",
    ]
