"""The market before the first day: staff, shops, products and buyers, each made as in life."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from random import Random
from typing import Any

import pyotp

from play.book import NOT_YET, Book, Good, Shop
from play.clock import ADDIS, at
from play.guard import Guard
from play.people import PASSWORD, Browser, Person, Staff, photo
from play.towns import (
    CAPITAL,
    MARKX,
    NOWHERE,
    QUIET_PART,
    Home,
    Sends,
    as_said,
    home_of_buyer,
    home_of_shop,
    sends_of_shop,
)
from play.typing import in_the_form
from play.units import SOLD_BY
from play.world import API, World

DOCUMENTS = ("owner_id", "business_licence", "tin_certificate", "shop_photo")
FOUNDING_ENDS = date(2027, 3, 31)

# How shops sell, and how many of each kind there are.
KINDS = ["rider"] * 14 + ["courier"] * 5 + ["counter"] * 3 + ["maker"] * 4 + ["digital"] * 4
METHODS = {
    "rider": ("seller_rider", "shop_collection"),
    "courier": ("partner_courier", "shop_collection"),
    "counter": ("shop_collection",),
    "maker": ("seller_rider", "shop_collection"),
    "digital": ("digital",),
}
# How news reaches a shop's owner: by Telegram, by email, or by either.
REACH = ("telegram", "telegram", "email", "both", "telegram", "email")
MADE = (
    "Hand-carved coffee table", "Wedding cake for fifty", "Tailored habesha kemis",
    "Leather school bag, your name on it", "Woven basket, any colour", "Painted name board",
    "Wooden baby cot", "Embroidered table cloth", "Portrait in oil", "Custom kitchen shelf",
)  # fmt: skip
DIGITAL = (
    ("file", "Amharic letters, a workbook"), ("key", "Antivirus for one year"),
    ("link", "Photo pack: the Simien mountains"), ("file", "Cooking injera, a small book"),
    ("key", "Office program for one computer"), ("link", "Music for a wedding, ten songs"),
)  # fmt: skip
PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


@dataclass
class Market:
    world: World
    book: Book
    guard: Guard
    chance: Random
    founder: Staff
    helper: Staff
    areas: list[str] = field(default_factory=list)
    # In the part of Addis Ababa for which staff have set no price (D-182).
    quiet_areas: list[str] = field(default_factory=list)
    # The one area of each other town, by the town's code (D-180), and where everybody lives.
    towns: dict[str, str] = field(default_factory=dict)
    homes: dict[str, Home] = field(default_factory=dict)
    buyers: list[Person] = field(default_factory=list)
    addresses: dict[str, str] = field(default_factory=dict)
    guests: int = 0
    phones: int = 0

    def a_phone(self) -> str:
        """A made-up number: none of the play's is in use by a person of the play twice."""
        self.phones += 1
        return f"+2519{40_000_000 + self.phones * 7:08d}"


def _founder(world: World, guard: Guard) -> Staff:
    """The first of MarkX's staff has an account like anybody, and is made staff on the server."""
    from markx.accounts import service
    from markx.accounts.models import StaffRole
    from markx.core.db import session_scope

    one = Staff(
        "Founder", "am", world, Browser("Founder", "198.18.0.1", guard),
        phone="+251911000100", telegram=9_000_001,
    )  # fmt: skip
    one.comes_by_telegram()
    with session_scope() as db:
        one.secret = service.create_staff(
            db, raw_phone=one.phone, name=one.name, role=StaffRole.SUPER_ADMIN, password=PASSWORD,
            actor_user_id=None,
        ).totp_secret  # fmt: skip
    one.role = "super_admin"
    one.steps_up()
    return one


def _helper(world: World, guard: Guard, founder: Staff) -> Staff:
    """The second accepts an invitation, and the founder confirms it (D-127)."""
    one = Staff(
        "Helper", "en", world, Browser("Helper", "198.18.0.2", guard),
        phone="+251911000200", telegram=9_000_002, email="helper@people.example",
    )  # fmt: skip
    one.comes_by_telegram()
    one.browser.post("/me/email", {"email": one.email, "password": PASSWORD})
    world.work()
    one.confirms_email()
    made = founder.browser.post(
        "/admin/staff/invitations", {"role": "operations", "name": one.name}
    )
    token = made["link"].split("#")[1]
    one.secret = one.browser.post("/me/team-invitation/staff-setup", {"token": token})[
        "totp_secret"
    ]
    code = pyotp.TOTP(one.secret).at(world.clock.now())
    one.browser.post(
        "/me/team-invitation/accept",
        {"token": token, "name": one.name, "password": PASSWORD, "totp_code": code},
    )
    founder.browser.post(f"/admin/staff/invitations/{made['invitation']['id']}/confirm")
    one.role = "operations"
    world.clock.move_to(world.clock.now() + timedelta(minutes=2))  # a new code
    one.comes_to_work()
    return one


def open_market(world: World, first_day: date, last_day: date, seed: int, buyers: int) -> Market:
    chance = Random(seed)  # noqa: S311 (a play, not a secret)
    guard = Guard()
    clock = world.clock
    clock.move_to(at(date(2026, 12, 14), "09:00"))
    founder = _founder(world, guard)
    helper = _helper(world, guard, founder)
    market = Market(world, Book(clock.now), guard, chance, founder, helper)
    _zones(market)

    # Who opens when. The free months of the first are over before the play begins, those of the
    # next end while it is played, the third have them to its end, and the last came too late.
    inside = [first_day + timedelta(days=n) for n in range(1, (last_day - first_day).days - 1)]
    opened: list[tuple[date, int]] = []
    for number in range(30):
        group = number % 4
        if group == 0:
            opened.append((date(2026, 12, 15), number))
        elif group == 1:
            ends = inside[number % len(inside)]
            opened.append((date(2027, 1, ends.day), number))
        elif group == 2:
            opened.append((date(2027, 3, 1 + number % 3), number))
        else:
            opened.append((first_day - timedelta(days=0), number))
    old = [n for n in range(buyers) if n % 4]
    comers = {date(2027, 2, 3 + n): [buyer for buyer in old if buyer % 5 == n] for n in range(5)}
    days = sorted({day for day, _ in opened} | set(comers))
    stock = first_day - timedelta(days=2)
    for day in [one for one in days if one < stock]:
        world.work()
        clock.move_to(at(day, "10:00"))
        market.founder.comes_to_work()
        market.helper.comes_to_work()
        for number in [n for when, n in opened if when == day]:
            _shop(market, number)
        for number in comers.get(day, []):
            _buyer(market, number)
        world.work()
        world.work()
        for person in market.buyers + [shop.owner for shop in market.book.shops]:
            if person.email and not person.email_works:
                person.confirms_email()
                if person.telegram:
                    person.connects_telegram()
        for shop in market.book.shops:
            if shop.id == "":
                _papers(market, shop)
        for shop in market.book.shops:
            if shop.approved_at == NOT_YET:
                _approve(market, shop)
        world.work()
    # The goods, two days before; the shops of the last group bring theirs on the first day.
    clock.move_to(at(stock, "09:00"))
    founder.comes_to_work()
    return market


def _zones(market: Market) -> None:
    staff_ = market.founder.browser
    for code, names in {
        "bole": ("Bole Medhanialem", "Gerji"), "piassa": ("Piassa", "Arat Kilo"),
        "sarbet": ("Sarbet", "Mekanisa"), QUIET_PART: ("Kality", "Akaki"),
    }.items():  # fmt: skip
        zone = staff_.post(
            "/admin/delivery/zones", {"code": code, "name_am": f"{code} አካባቢ", "name_en": code}
        )
        for name in names:
            staff_.post(
                f"/admin/delivery/zones/{zone['id']}/areas",
                {"name_am": f"{name} ሰፈር", "name_en": name},
            )
        for method, fee in MARKX.items() if code != QUIET_PART else ():
            staff_.put(
                f"/admin/delivery/zones/{zone['id']}/rates",
                {
                    "method": method,
                    "fee_santim": in_the_form(fee, price=True),
                    "promised_hours": 24,
                },
            )
    for zone in staff_.get("/admin/delivery/zones"):
        there = market.quiet_areas if zone["code"] == QUIET_PART else market.areas
        there += [area["id"] for area in zone["areas"]]
    # The list that a buyer searches has the areas of Addis Ababa and all other towns.
    for place in staff_.get("/delivery/places")["places"]:
        if place["area_id"] not in market.areas + market.quiet_areas:
            market.towns[place["zone"]] = place["area_id"]


def _comes(market: Market, person: Person) -> None:
    if person.email:
        person.comes_by_email()
    else:
        person.comes_by_telegram()


def _shop(market: Market, number: int) -> None:
    reach = REACH[number % len(REACH)]
    name = f"Shop {number + 1:02d}"
    language = "am" if number % 5 < 3 else "en"
    owner = Person(
        f"Owner of {name}", language, market.world,
        Browser(f"Owner of {name}", f"198.18.1.{number + 1}", market.guard),
        phone=market.a_phone(),
        email=f"owner{number + 1}@shops.example" if reach != "telegram" else None,
        telegram=8_000_000 + number if reach != "email" else None,
    )  # fmt: skip
    _comes(market, owner)
    kind = KINDS[number]
    market.book.shops.append(
        Shop(
            name=name, slug="", id="", owner=owner, people=[owner], approved_at=NOT_YET,
            free_until=None, legal_name=f"{name} Trading PLC", tin=f"{7_000_000_000 + number}",
            phone=owner.phone, kind=kind, home=home_of_shop(number), sends=sends_of_shop(number),
        )
    )  # fmt: skip


def _papers(market: Market, shop: Shop) -> None:
    """The application, its four papers, where the shop is paid, and "Send"."""
    browser = shop.owner.browser
    made = browser.post(
        "/seller/applications",
        {
            "kind": "business", "legal_name": shop.legal_name, "trade_name": shop.name,
            "tin": shop.tin, "licence_number": f"AA/14/2/{shop.tin[-6:]}/2018",
            "contact_phone": shop.phone, "shop_address": f"Merkato, shop {shop.tin[-2:]}",
            "town": shop.home.town, "place_name": shop.home.typed,
        },
    )  # fmt: skip
    shop.id, shop.slug = made["id"], made["store"]["slug"]
    for paper in DOCUMENTS:
        browser.do(
            "POST", f"/seller/{shop.id}/documents", data={"doc_type": paper},
            files={"file": ("paper.png", photo(len(paper)), "image/png")},
        )  # fmt: skip
    browser.put(
        f"/seller/{shop.id}/payout-account",
        {
            "kind": "bank", "provider_name": "Commercial Bank of Ethiopia",
            "account_name": shop.legal_name, "account_number": f"1000{shop.tin}",
        },
    )  # fmt: skip
    # Whoever has nothing to say about it says nothing.
    if shop.sends is not NOWHERE and shop.sends != Sends():
        browser.put(f"/seller/{shop.id}/delivery", as_said(shop.sends))
    # Whoever sends by bus is paid by phone, and writes where.
    if shop.kind == "digital" or shop.sends.by == "transport":
        browser.put(
            f"/seller/{shop.id}/buyer-payment-account",
            {"kind": "telebirr", "account_name": shop.name, "account_number": "0" + shop.phone[4:]},
        )
    browser.post(f"/seller/{shop.id}/submit")


def _approve(market: Market, shop: Shop) -> None:
    helper = market.helper.browser
    for paper in helper.get(f"/admin/sellers/{shop.id}")["documents"]:
        helper.post(
            f"/admin/sellers/{shop.id}/documents/{paper['id']}/review", {"decision": "accepted"}
        )
    # A shop in another town is seen in a video call (D-180).
    seen = "visit" if shop.home.town == CAPITAL else "video_call"
    done = helper.post(
        f"/admin/sellers/{shop.id}/approve",
        {"verification_level": 2, "seen": seen, "payout_account_name_matches": True},
    )
    assert done["seen_how"] == seen, done
    shop.approved_at = market.world.clock.now()
    day = shop.approved_at.astimezone(ADDIS).date()
    if day <= FOUNDING_ENDS:
        # Three months, to the end of the same day of the month.
        months = day.month - 1 + 3
        last = date(day.year + months // 12, months % 12 + 1, day.day)
        shop.free_until = at(last + timedelta(days=1), "00:00")


def opens_today(market: Market, number: int) -> None:
    """A shop that comes on the first day, after the founding period."""
    _shop(market, number)
    shop = market.book.shops[-1]
    market.world.work()
    if shop.owner.email:
        shop.owner.confirms_email()
        if shop.owner.telegram:
            shop.owner.connects_telegram()
    _papers(market, shop)
    _approve(market, shop)


def _buyer(market: Market, number: int) -> None:
    """Every third has only an address, every third only Telegram, and the rest have both."""
    language = "en" if number % 5 == 0 else "am"
    has = number % 3
    name = f"Buyer {number + 1:03d}"
    person = Person(
        name, language, market.world,
        Browser(name, f"198.19.{number // 200}.{number % 200 + 1}", market.guard),
        phone=market.a_phone(),
        email=f"buyer{number + 1}@people.example" if has != 1 else None,
        telegram=6_000_000 + number if has != 0 else None,
    )  # fmt: skip
    _comes(market, person)
    market.homes[name] = home_of_buyer(number)
    place = place_of(market, person)
    market.addresses[name] = person.browser.post("/me/addresses", place)["id"]
    market.buyers.append(person)


def comes_new(market: Market, number: int) -> None:
    """Somebody whose account is new when the play begins."""
    _buyer(market, number)
    person = market.buyers[-1]
    if person.email:
        market.world.work()
        person.confirms_email()
        if person.telegram:
            person.connects_telegram()


def place_of(market: Market, person: Person) -> dict[str, Any]:
    number = person.phone[-5:]
    home = market.homes[person.name]
    areas = market.areas if home.town == CAPITAL else [market.towns[home.town]]
    if home.part:
        areas = market.quiet_areas
    return {
        "recipient_name": person.name, "phone": person.phone,
        "delivery_area_id": market.chance.choice(areas), "place_name": home.typed,
        "landmark": f"The green gate number {number}", "driver_notes": f"Ring twice, bell {number}",
    }  # fmt: skip


def bring_goods(market: Market, shops: list[Shop], every: list[Shop], products: int) -> None:
    """The products of these shops, of so many that are divided over all of them."""
    rows = list(
        csv.DictReader(
            (API / "search_eval" / "pretend_market" / "goods.csv").open(encoding="utf-8")
        )
    )
    rows = rows[: products - len(MADE * 2) - len(DIGITAL * 4)]
    categories = {
        c["slug"]: c["id"]
        for c in _flat(market.founder.browser.get("/admin/catalog/categories"))
    }  # fmt: skip
    dealers = [shop for shop in every if shop.kind != "digital"]
    for at_, row in enumerate(rows):
        shop = dealers[at_ % len(dealers)]
        if shop not in shops:
            continue
        price = int(row["price_birr"]) * 100
        listing: dict[str, Any] = {
            "category_id": categories[row["category"]],
            "price_santim": price + at_ % 7 * 5,  # some with cents
            "quantity": market.chance.choice((1, 2, 3, 5, 8, 12, 20)),
        }
        if price <= 300_000 and at_ % 3 != 1 and row["category"] not in ("shoes", "clothing"):
            # Cheap things are there in plenty, and every second of them is sold by the kilo, the metre
            # and so on (D-215).
            listing["quantity"] = market.chance.choice((40, 60, 90))
            if at_ % 2:
                listing["unit"] = SOLD_BY[at_ // 2 % len(SOLD_BY)]
        if row["category"] in ("shoes", "clothing") and at_ % 2:
            # Every second pair of shoes and every second piece of clothing comes in sizes (D-209).
            listing["sizes"] = (
                ("39", "40", "41", "42") if row["category"] == "shoes" else ("S", "M", "L", "XL")
            )
        for language in ("en", "am"):
            if row[f"name_{language}"]:
                listing[f"title_{language}"] = row[f"name_{language}"]
                listing[f"description_{language}"] = row[f"name_{language}"] + "."
        _list(market, shop, listing, at_)
    makers = [shop for shop in every if shop.kind == "maker"]
    for at_, title in enumerate(MADE * 2):
        shop = makers[at_ % len(makers)]
        if shop in shops:
            _list(
                market, shop,
                {
                    "category_id": categories["handmade-and-crafts"], "title_en": f"{title} {at_ + 1}",
                    "description_en": f"{title}, made for you.", "price_santim": 180_000 + at_ * 12_345,
                    "made_to_order_days": 2 + at_ % 6, "handmade": True,
                },
                1000 + at_,
            )  # fmt: skip
    sellers = [shop for shop in every if shop.kind == "digital"]
    for at_, (kind, title) in enumerate(DIGITAL * 4):
        shop = sellers[at_ % len(sellers)]
        if shop in shops:
            more = {"digital_link": f"https://files.example/{at_}"} if kind == "link" else {}
            _list(
                market, shop,
                {
                    "category_id": categories["ebooks-and-documents"], "title_en": f"{title} {at_ + 1}",
                    "description_en": f"{title}.", "price_santim": 25_000 + at_ * 1_111,
                    "digital_delivery": kind, **more,
                },
                2000 + at_,
            )  # fmt: skip


def _flat(tree: Any) -> list[dict[str, Any]]:
    out = []
    for one in tree:
        out.append(one)
        out += _flat(one.get("children") or [])
    return out


def _list(market: Market, shop: Shop, listing: dict[str, Any], seed: int) -> None:
    methods = METHODS[shop.kind]
    digital = listing.get("digital_delivery")
    sizes, pieces = listing.pop("sizes", ()), listing.get("quantity", 0)
    # The first size has most of them, and the largest costs more in every second product.
    each = [(size, max(pieces - 2 * at_, 0)) for at_, size in enumerate(sizes)]
    more = {sizes[-1]: listing["price_santim"] + 15_000} if sizes and seed % 4 == 1 else {}
    if sizes:
        listing |= {
            "quantity": 0, "differs_in": [{"kind": "size"}],
            "choices": [
                {"words": [size], "quantity": there,
                 "price_santim": in_the_form(more[size], price=True) if size in more else None}
                for size, there in each
            ],
        }  # fmt: skip
    body = {
        "condition": "new", "accepts_banned_list": True,
        "delivers_by_seller_rider": "seller_rider" in methods,
        "delivers_by_partner_courier": "partner_courier" in methods,
        "offers_shop_collection": "shop_collection" in methods, **listing,
        "price_santim": in_the_form(listing["price_santim"], price=True),
        # One product in seven of a shop that sends to other towns stays in its own (D-180).
        "own_town_only": bool(shop.sends.by) and not digital and seed % 7 == 3,
    }  # fmt: skip
    if digital:
        for one in ("delivers_by_seller_rider", "offers_shop_collection"):
            body[one] = False
    made = shop.owner.browser.do(
        "POST", f"/seller/{shop.id}/listings", data={"listing": json.dumps(body)},
        files=[("photos", ("photo.png", photo(seed), "image/png"))],
    )  # fmt: skip
    if digital == "file":
        shop.owner.browser.do(
            "POST", f"/seller/{shop.id}/listings/{made['product_id']}/digital-file",
            files={"file": ("book.pdf", PDF, "application/pdf")},
        )  # fmt: skip
    for choice, (size, there) in zip(made["choices"], each, strict=True):
        one = shop.owner.browser.get(f"/seller/{shop.id}/offers/{choice['offer_id']}")
        good = Good(
            offer_id=choice["offer_id"], product_id=made["product_id"], variant_id=one["variant_id"],
            slug=made["slug"], name=f"{made['title']} {size}", shop=shop,
            price=more.get(size, listing["price_santim"]), on_hand=there, kind="stock",
            confirmed_at=market.world.clock.now(), methods=methods, stays=bool(body["own_town_only"]),
            size=size, own_price=size in more,
        )  # fmt: skip
        shop.goods.append(good)
        market.book.goods[good.offer_id] = good
    if sizes:
        return
    offer = shop.owner.browser.get(f"/seller/{shop.id}/offers/{made['offer_id']}")
    days = listing.get("made_to_order_days", 0)
    good = Good(
        offer_id=made["offer_id"], product_id=made["product_id"], variant_id=offer["variant_id"],
        slug=made["slug"], name=made["title"], shop=shop, price=listing["price_santim"],
        on_hand=listing.get("quantity", 0), kind="made" if days else digital or "stock",
        confirmed_at=market.world.clock.now(), methods=methods, days=days,
        stays=bool(body["own_town_only"]), unit=listing.get("unit", "piece"),
    )  # fmt: skip
    shop.goods.append(good)
    market.book.goods[good.offer_id] = good
