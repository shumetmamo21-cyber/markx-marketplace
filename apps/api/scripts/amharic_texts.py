"""Writes the list of every Amharic text that somebody has to read (D-157).

    cd apps/web && node scripts/where-texts.mjs      which page reads which text
    cd apps/api && uv run python -m scripts.amharic_texts

The list, `markx/amharic/texts.json`, goes with the program, so the page "Amharic to read"
always shows the texts of the version that is running. A test says when a text was changed
and this was not run (`--check`). Each pair of an Amharic and an English text stands in it
once, with every place where it is met, in the order in which people meet them.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from scripts.amharic_sources import API, MESSAGES_AM, MESSAGES_EN, Found, every_text, leaves

LIST = API / "markx" / "amharic" / "texts.json"
PAGES = API / "scripts" / "amharic_pages.json"

BUYER, MESSAGES, SHOP, REFUSALS, STAFF, WORDS = 1, 2, 3, 4, 5, 6
PARTS = (BUYER, MESSAGES, SHOP, REFUSALS, STAFF, WORDS)

# Every page, in the order in which people come to them, with the text that names it.
SHOP_FRONT = {
    "/deliver-to": "town.ask",
    "/*": "reading.at.everyPage",
    "/": "reading.at.front",
    "/categories": "home.allCategories",
    "/c/[slug]": "reading.at.category",
    "/search": "reading.at.search",
    "/p/[slug]": "reading.at.product",
    "/p/[slug]/share": "reading.at.sharing",
    "/s/[slug]": "reading.at.shop",
    "/s/[slug]/share": "reading.at.sharing",
    "/s/[slug]/search": "reading.at.shop",
    "/cart": "cart.title",
    "/checkout": "checkout.title",
    "/checkout/guest": "guest.title",
    "/track/[id]": "reading.at.guestOrder",
    "/track/[id]/*": "errors.orderGone",
    "/sign-in": "auth.title",
    "/tg": "telegramApp.opening",
    "/register": "email.registerTitle",
    "/confirm-email": "email.confirmTitle",
    "/forgot-password": "email.forgotTitle",
    "/reset-password": "email.resetTitle",
    "/keep-telegram": "telegramOff.keepTitle",
    "/delete-account": "leaving.title",
    "/google": "google.title",
    "/track/[id]/delete": "leaving.orderLink",
    "/lost-order": "lostOrder.title",
    "/order-emails": "orderEmails.title",
    "/account": "account.title",
    "/orders": "orders.title",
    "/orders/[id]": "reading.at.order",
    "/reviews": "reviews.title",
    "/invitation": "invited.title",
    "/rules/[kind]": "reading.at.rule",
    "/help": "help.title",
    "/hidden": "hidden.title",
    "/[...missing]": "reading.at.notFound",
    "/reading": "reading.title",
}
SELLER_CENTRE = {
    "/rider": "rider.title",
    "/selling": "guide.title",
    "/ask": "ask.title",
    "/banned-items": "banned.title",
    "/seller": "seller.applyTitle",
    "/seller/owed": "billPay.owedTitle",
    "/seller/*": "reading.at.everyPage",
    "/seller/[sellerId]/*": "reading.at.everyPage",
    "/seller/[sellerId]": "staffMenu.today",
    "/seller/[sellerId]/listings/new": "listings.new",
    "/seller/[sellerId]/listings": "listings.title",
    "/seller/[sellerId]/listings/[productId]": "listings.title",
    "/seller/[sellerId]/photos/[productId]": "seller.photosLink",
    "/seller/[sellerId]/offers": "seller.offersTitle",
    "/seller/[sellerId]/price-list": "seller.priceListTitle",
    "/seller/[sellerId]/offers/new": "seller.addOfferTitle",
    "/seller/[sellerId]/offers/propose": "seller.proposeTitle",
    "/seller/[sellerId]/orders": "seller.navOrders",
    "/seller/[sellerId]/orders/[orderId]": "reading.at.order",
    "/seller/[sellerId]/buyers-pay": "digitalPay.title",
    "/seller/[sellerId]/customers": "seller.customersTitle",
    "/seller/[sellerId]/posts": "posts.title",
    "/seller/[sellerId]/wishes": "seller.wishesTitle",
    "/seller/[sellerId]/reviews": "seller.reviewsTitle",
    "/seller/[sellerId]/questions": "questions.shopTitle",
    "/seller/[sellerId]/performance": "seller.performanceTitle",
    "/seller/[sellerId]/refused": "refusing.nav",
    "/seller/[sellerId]/team": "seller.teamTitle",
    "/seller/[sellerId]/store": "seller.storeTitle",
    "/seller/[sellerId]/hours": "hours.title",
    "/seller/[sellerId]/delivery": "sending.title",
    "/seller/[sellerId]/legal": "seller.legalTitle",
    "/seller/[sellerId]/documents": "seller.documentsTitle",
    "/seller/[sellerId]/payout": "seller.payoutTitle",
    "/seller/[sellerId]/bills": "seller.billsTitle",
    "/seller/[sellerId]/bills/[billId]": "seller.billsTitle",
}
STAFF_AREA = {
    "/admin/sign-in": "admin.signInTitle",
    "/admin/new-authenticator": "staffKeys.pageTitle",
    "/admin/*": "reading.at.everyPage",
    "/admin": "staffMenu.today",
    "/admin/more": "staffMenu.more",
    "/admin/my-sign-in": "staffKeys.title",
    "/admin/problems": "admin.navProblems",
    "/admin/orders": "admin.navOrders",
    "/admin/dispatch": "admin.navDispatch",
    "/admin/without-sale": "admin.navWithoutSale",
    "/admin/sellers": "admin.navSellers",
    "/admin/sellers/[id]": "admin.navSellers",
    "/admin/invitations": "admin.navInvitations",
    "/admin/shops-to-call": "admin.navToCall",
    "/admin/shut-out": "refusing.staffTitle",
    "/admin/products": "admin.navProducts",
    "/admin/products/new": "admin.productNew",
    "/admin/products/[id]": "admin.navProducts",
    "/admin/catalog": "admin.navCatalog",
    "/admin/listings": "admin.navListings",
    "/admin/questions": "questions.staffTitle",
    "/admin/pictures": "admin.navPictures",
    "/admin/asked-for": "admin.navAsked",
    "/admin/reviews": "admin.navReviews",
    "/admin/channels": "channels.title",
    "/admin/for-shops": "forShops.title",
    "/admin/reports": "admin.navReports",
    "/admin/setup": "admin.navSetup",
    "/admin/bills": "admin.navBills",
    "/admin/bills/send": "admin.navBills",
    "/admin/bills/[id]": "admin.navBills",
    "/admin/fees": "admin.navFees",
    "/admin/exports": "admin.navExports",
    "/admin/accounts": "admin.navAccounts",
    "/admin/data-requests": "admin.navDataRequests",
    "/admin/staff": "admin.navStaff",
    "/admin/dashboard": "admin.navDashboard",
    "/admin/ops": "admin.navOps",
    "/admin/search": "admin.navSearch",
    "/admin/places": "places.title",
    "/admin/delivery": "admin.navDelivery",
    "/admin/settings": "admin.navSettings",
    "/admin/audit": "admin.navAudit",
    "/admin/before-customers": "launch.title",
    "/admin/rules": "admin.navRules",
    "/admin/rules/[kind]": "admin.navRules",
    "/admin/rules/[kind]/print": "admin.navRules",
    "/admin/amharic": "admin.navReading",
    "/admin/amharic/corrections": "admin.navReading",
}
ROUTES = {**SHOP_FRONT, **SELLER_CENTRE, **STAFF_AREA}
ORDER = {route: number for number, route in enumerate(ROUTES)}

# The frame around every page.
FRAME = {"nav", "menu", "footer", "brand", "meta"}
# Groups of the messages whose readers are known whatever page loads them.
OF_THE_GROUP = {
    "notifications": MESSAGES, "apiErrors": REFUSALS, "admin": STAFF, "staffMenu": STAFF,
    "today": STAFF, "staffKeys": STAFF, "seller": SHOP, "listings": SHOP, "firstSteps": SHOP,
    "applying": SHOP, "guide": SHOP, "banned": SHOP, "moneyProof": SHOP, "catalogue": SHOP,
    "reading": STAFF,
}  # fmt: skip
MET_PART = {
    "places": BUYER,
    "bot": MESSAGES, "sms": MESSAGES, "telegram": MESSAGES, "phone": MESSAGES, "email": MESSAGES,
    "staffMessage": MESSAGES, "settings": STAFF, "notice": BUYER, "checkoutRefusal": BUYER, "choice": BUYER,
    "dates": BUYER,
    "prices": BUYER, "errors": BUYER, "language": BUYER, "words": WORDS,
}  # fmt: skip
PLACES_SAID = 2


def _pages_of(key: str, pages: dict[str, list[str]]) -> list[str]:
    """A text's pages; one that is only read as "one of its group" has the group's."""
    if key in pages:
        return pages[key]
    while "." in key:
        key = key.rpartition(".")[0]
        if f"{key}.*" in pages:
            return pages[f"{key}.*"]
    return []


def _place_of(found: Found, pages: dict[str, list[str]]) -> tuple[int, int, list[str]]:
    """The part it belongs to, how early in it, and the pages (or the kind of message)."""
    if found.met:
        first = {
            "notice": "/checkout",
            "checkoutRefusal": "/checkout",
            "choice": "/p/[slug]",
            "settings": "/admin/settings",
        }.get(found.met)
        early = ORDER[first] if first else len(ORDER)
        return MET_PART[found.met], early, [found.met]
    group = found.place.split(".")[0]
    routes = _pages_of(found.place, pages)
    unknown = [route for route in routes if route not in ROUTES]
    if unknown:
        raise SystemExit(f"{unknown}: name this page in ROUTES (scripts/amharic_texts.py)")
    part = OF_THE_GROUP.get(group)
    if part is None:
        front = any(route in SHOP_FRONT for route in routes)
        part = BUYER if front or not routes else SHOP if any(
            route in SELLER_CENTRE for route in routes) else STAFF  # fmt: skip
    if part in (MESSAGES, REFUSALS):
        # Before what leaves by Telegram, email and SMS.
        return part, 0, ["inApp" if part == MESSAGES else "refusals"]
    if group in FRAME:
        return part, 0, ["/*"]
    own = {BUYER: SHOP_FRONT, SHOP: SELLER_CENTRE, STAFF: STAFF_AREA}[part]
    # A frame loads what its pages may need: said only when no page of its own is known.
    here = [route for route in routes if route in own and not route.endswith("*")]
    here = here or [route for route in routes if route in own] or routes
    here = sorted(here, key=ORDER.__getitem__)
    return part, ORDER[here[0]] if here else len(ORDER), here


def _in_words(here: list[str], part: int, words: dict[str, str]) -> str:
    if not here:
        return words["reading.at.manyPages"]
    if not here[0].startswith("/"):
        at = here[0]
        return words["admin.navSettings" if at == "settings" else f"reading.at.{at}"]
    names = list(dict.fromkeys(words[ROUTES[route]] for route in here))
    comma = "፣ " if words["reading.at.andMore"].startswith("{places}፣") else ", "
    if len(names) > 5:
        said = words["reading.at.manyPages"]
    elif len(names) > PLACES_SAID:
        said = words["reading.at.andMore"].replace("{places}", comma.join(names[:PLACES_SAID]))
    else:
        said = comma.join(names)
    area = {SHOP: "seller.title", STAFF: "admin.title"}.get(part)
    if area is None or all(route in SHOP_FRONT for route in here):
        return said
    return f"{words[area]} › {said}"


def build() -> list[dict[str, Any]]:
    words = {
        language: {".".join(key): text for key, text in leaves(json.loads(file.read_text("utf-8")))}
        for language, file in (("am", MESSAGES_AM), ("en", MESSAGES_EN))
    }
    pages = json.loads(PAGES.read_text(encoding="utf-8"))
    entries: dict[tuple[str, str], dict[str, Any]] = {}
    for number, found in enumerate(every_text()):
        part, early, here = _place_of(found, pages)
        entry = entries.setdefault(
            (found.am, found.en),
            {
                "at": (part, early, number),
                "am": found.am,
                "en": found.en,
                "where": [],
                "word": found.word,
            },
        )
        entry["at"] = min(entry["at"], (part, early, number))
        where = {language: _in_words(here, part, words[language]) for language in ("am", "en")}
        if where not in entry["where"]:
            entry["where"].append(where)
    return [
        {"part": entry["at"][0], "am": entry["am"], "en": entry["en"],
         "where_am": "፤ ".join(one["am"] for one in entry["where"][:3]),
         "where_en": "; ".join(one["en"] for one in entry["where"][:3]),
         **({"word": entry["word"]} if entry["word"] else {})}
        for entry in sorted(entries.values(), key=lambda one: one["at"])
    ]  # fmt: skip


def as_file(entries: list[dict[str, Any]]) -> str:
    """One text to a line, so that a change of one text is a change of one line."""
    return "[\n" + ",\n".join(json.dumps(one, ensure_ascii=False) for one in entries) + "\n]\n"


def main(argv: list[str]) -> int:
    made = as_file(build())
    if "--check" in argv:
        return 0 if Path(LIST).read_text(encoding="utf-8") == made else 1
    LIST.write_text(made, encoding="utf-8")
    sys.stdout.write(f"{len(json.loads(made))} texts\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
