"""Feature switches and limits (blueprint F.2, Q.6 "Switches").

Every setting has a default in code, so a fresh database behaves sensibly. A
row in the `settings` table overrides the default. Staff change settings in the
admin console, and every change is written to the audit log.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from email.errors import HeaderParseError
from email.headerregistry import Address
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.core.brand import named
from markx.core.config import get_config
from markx.core.errors import NotFound, ValidationFailed
from markx.core.models import Setting
from markx.core.settings_am import DESCRIPTIONS_AM

Kind = Literal["bool", "int", "str", "date"]

# A day setting (D-117) holds one day as "2027-03-31", within these years.
_ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
EARLIEST_DAY = date(2026, 1, 1)
LATEST_DAY = date(2099, 12, 31)


@dataclass(frozen=True, slots=True)
class SettingSpec:
    key: str
    default: bool | int | str
    kind: Kind
    description: str
    minimum: int | None = None
    # For a number its largest value; for text its most characters (D-116).
    maximum: int | None = None


# The founder's rule for Gmail (P-122-1): under 400 in any 24 hours; a mailbox there may send 500.
GMAIL_A_DAY = 399
# For any other mail service the founder enters what it allows (D-197, PROVISIONAL P-197-1).
MOST_A_DAY = 100_000
_ONE_ADDRESS = re.compile(r"[A-Za-z0-9._%+-]{1,64}@([A-Za-z0-9-]{1,63}\.)+[A-Za-z]{2,24}")


def most_emails_a_day() -> int:
    """399 with Gmail, and as long as no mail server is set."""
    server = get_config().email_smtp_server or "smtp.gmail.com"
    google = server.endswith((".gmail.com", ".googlemail.com")) or server.endswith(".google.com")
    return GMAIL_A_DAY if google else MOST_A_DAY


_WRITTEN: tuple[SettingSpec, ...] = (
    # Sellers
    # The founder's decision of 9 December 2026 (D-118): anyone signed in may
    # apply to sell, replacing blueprint D.3's "invite-only at launch"; staff
    # still review every application. Switched on again, only invited people
    # may apply, as before.
    SettingSpec(
        "sellers.invite_only",
        False,
        "bool",
        "Only invited sellers may apply. Off since the founder's decision of 9 December 2026 "
        "(D-118): anyone signed in may apply, and staff review every application.",
    ),
    SettingSpec(
        "sellers.individual_enabled",
        False,
        "bool",
        "Individual sellers may apply. Off until the founder's legal check (section O, question 10).",
    ),
    SettingSpec(
        "sellers.min_level_to_publish",
        2,
        "int",
        "Verification level a seller needs before its offers are shown.",
        0,
        3,
    ),
    SettingSpec(
        "sellers.invitation_valid_days",
        14,
        "int",
        "Days an invitation to apply stays open.",
        1,
        90,
    ),
    SettingSpec(
        "sellers.starter_seats",
        2,
        "int",
        "Members a seller on the free plan may have, the owner included (blueprint D.4).",
        1,
        50,
    ),
    SettingSpec(
        "sellers.payout_cooling_off_hours",
        72,
        "int",
        "Hours before a changed payout account takes effect (S-13).",
        0,
        720,
    ),
    SettingSpec(
        "sellers.recheck_after_days",
        365,
        "int",
        "Days after which a seller's verification is checked again (blueprint D.3).",
        30,
        730,
    ),
    SettingSpec(
        "sellers.document_max_bytes",
        # PROVISIONAL (P-156-3): as large as a phone's own camera writes a photo. The phone
        # sends far less (D-156); nginx lets this much through on that one address.
        65_000_000,
        "int",
        "Largest document photo a seller may upload, in bytes.",
        10_000,
        65_000_000,
    ),
    # Hours and absence (D-171).
    SettingSpec(
        "sellers.new_shop_open_on_sunday",
        False,
        "bool",
        "PROVISIONAL (P-171-1): whether a new shop begins with Sunday as an open day. Off: it begins "
        "with Monday to Saturday in the hours below, and changes them itself.",
    ),
    SettingSpec(
        "questions.per_person_a_day",
        10,
        "int",
        "PROVISIONAL (P-172-1): how many questions one person may ask shops in 24 hours.",
        1,
        100,
    ),
    SettingSpec(
        "questions.per_product_a_day",
        3,
        "int",
        "PROVISIONAL (P-172-2): how many of them may be about one product.",
        1,
        20,
    ),
    SettingSpec(
        "questions.per_shop_a_day",
        300,
        "int",
        "PROVISIONAL (P-208-7): how many questions one shop gets in 24 hours. Then the page asks "
        "people to come back tomorrow.",
        1,
        1000,
    ),
    SettingSpec(
        "questions.waits_after_hours",
        24,
        "int",
        'PROVISIONAL (P-172-4): after how many hours without an answer a shop stands in "Shops to '
        'call" and the buyer is told. Days on which the shop is closed do not count.',
        1,
        240,
    ),
    SettingSpec(
        "questions.asker_kept_days",
        90,
        "int",
        "PROVISIONAL (P-172-5): how long [[brand]] knows who asked a question. The words stay.",
        7,
        3650,
    ),
    SettingSpec(
        "orders.longest_wait_days",
        3,
        "int",
        "PROVISIONAL (P-171-2): days an order may wait for its shop to open. When the shop stays "
        "closed for longer, no order is taken, and the page says from when it is possible again.",
        1,
        14,
    ),
    SettingSpec(
        "sellers.away_at_most_days",
        30,
        "int",
        "PROVISIONAL (P-171-3): how many days ahead a shop may say that it is away.",
        1,
        90,
    ),
    SettingSpec(
        "sellers.away_after_unanswered",
        3,
        "int",
        "PROVISIONAL (P-171-4): after so many orders in a row without an answer, due on two "
        "different days at least (D-184), [[brand]] says for the shop that it is away, until it comes back "
        "with one press. 0 switches this off.",
        0,
        20,
    ),
    # Offers
    SettingSpec(
        "offers.sink_after_days",
        3,
        "int",
        "An offer whose price was not confirmed for this many days sinks in the ranking.",
        1,
        60,
    ),
    SettingSpec(
        "offers.stale_after_days",
        14,
        "int",
        "An offer whose price was not confirmed for this many days is hidden (blueprint D.7). Its "
        "shop is told three days and one day before (D-139); with 1 it is not.",
        1,
        90,
    ),
    # Orders
    SettingSpec(
        "orders.response_window_minutes",
        30,
        "int",
        "How long a seller has to answer an order that comes while the shop is open and stays open for "
        "as long.",
        5,
        1440,
    ),
    SettingSpec(
        "orders.after_opening_minutes",
        120,
        "int",
        "PROVISIONAL (P-184-1): an order that comes while the shop is closed, or so late that it closes "
        "before the time to answer is over, can be answered until the shop has been open for so many "
        "minutes.",
        5,
        1440,
    ),
    SettingSpec(
        "orders.waits_at_shop_days",
        3,
        "int",
        "PROVISIONAL (P-184-2): goods that are packed and have waited at the shop for so many days, "
        "without those on which it was closed, stand among the orders that need somebody.",
        1,
        14,
    ),
    SettingSpec(
        "orders.business_open_hour",
        8,
        "int",
        "Business day start, Addis Ababa time (24-hour clock).",
        0,
        23,
    ),
    SettingSpec(
        "orders.business_close_hour",
        20,
        "int",
        "Business day end, Addis Ababa time (24-hour clock).",
        1,
        24,
    ),
    SettingSpec(
        "orders.fulfilment_hold_days",
        14,
        "int",
        "Days a confirmed order keeps its stock held while it is packed and delivered.",
        1,
        90,
    ),
    SettingSpec(
        "orders.problem_window_hours",
        72,
        "int",
        "How long after delivery a buyer may report a problem.",
        1,
        720,
    ),
    SettingSpec(
        "orders.problem_decision_hours",
        48,
        "int",
        "Hours staff have to decide a reported problem (blueprint D.17).",
        1,
        720,
    ),
    SettingSpec(
        "orders.digital_silence_hours",
        24,
        "int",
        "PROVISIONAL (P-132-2): hours after the buyer of a digital product first said “I have "
        "paid” during which the shop may answer. After them, or at once when the shop says it "
        "received nothing, the buyer can ask [[brand]] for help (D-132).",
        1,
        336,
    ),
    SettingSpec(
        "orders.max_open_direct_orders",
        3,
        "int",
        "Open pay-at-the-door orders one buyer may hold (blueprint D.10, AD-13).",
        1,
        50,
    ),
    SettingSpec(
        "orders.max_order_value_santim",
        30_000_000,
        "int",
        "Largest order total accepted, in santim (AD-13).",
        100,
        10_000_000_000,
    ),
    # The founder's decision of 28 December 2026 (D-180): the 3% is taken from the goods, so no shop
    # hides its price in the delivery. The number is PROVISIONAL (P-180-1).
    SettingSpec(
        "delivery.max_fee_santim",
        300_000,
        "int",
        "PROVISIONAL (P-180-1, D-180): the highest price, in santim, that a shop may ask for one "
        "delivery. A price above it is not offered to buyers until the shop lowers it.",
        0,
        10_000_000,
    ),
    # Order life-cycle hardening (D-099). PROVISIONAL (P-099-1 to P-099-6,
    # D-099): every value below is the engineer's safe default, a business
    # choice THE FOUNDER MUST CONFIRM OR CHANGE BEFORE MARKX GOES LIVE.
    #   M6: a part on the road or after a failed handover that nobody moves on
    #   is reported to staff once its limit passes, and stops taking one of the
    #   buyer's open-order places. It is never ended and its stock is never
    #   released by the system (`orders.service.stalled_delivery`).
    SettingSpec(
        "orders.out_for_delivery_limit_hours",
        48,
        "int",
        "PROVISIONAL (P-099-1), to be confirmed before going live: hours a part may stay out "
        "for delivery (never less than its promised delivery time) before staff are asked to "
        "follow it up; it then stops counting against the buyer's open orders. Its stock stays "
        "held until the shop or staff settle it.",
        1,
        720,
    ),
    SettingSpec(
        "orders.delivery_failed_limit_hours",
        72,
        "int",
        "PROVISIONAL (P-099-2), to be confirmed before going live: hours a part may wait after "
        "a failed handover, neither retried nor returned, before staff are asked to follow it "
        "up; it then stops counting against the buyer's open orders. Its stock stays held "
        "until the shop or staff settle it.",
        1,
        720,
    ),
    #   H2: how much of a shop's stock one buyer's unanswered orders may hold,
    #   and a pause after repeated cancellations (`orders.service.place_order`).
    SettingSpec(
        "orders.max_unconfirmed_units_per_offer",
        5,
        "int",
        "Pieces of one product that somebody may have ordered whose phone number nobody has "
        "confirmed, while the shop has not answered yet (P-099-3; the founder's decision of 2 "
        "January 2027, D-215). Whoever has confirmed it orders as many as the shop has.",
        1,
        100,
    ),
    SettingSpec(
        "orders.max_unconfirmed_units_per_seller",
        10,
        "int",
        "Pieces of all the goods of one shop together that somebody may have ordered whose phone "
        "number nobody has confirmed, while the shop has not answered yet (P-099-4, D-215).",
        1,
        200,
    ),
    SettingSpec(
        "orders.cancellations_before_cooldown",
        3,
        "int",
        "PROVISIONAL (P-099-5), to be confirmed before going live: orders a buyer may cancel "
        "within the cool-down period below before new orders are refused for a while. For "
        "guests, who may cancel since F-28, counted per phone number and per network address "
        "(D-109).",
        1,
        50,
    ),
    SettingSpec(
        "orders.cancellation_cooldown_hours",
        24,
        "int",
        "PROVISIONAL (P-099-6), to be confirmed before going live: the period in which "
        "cancellations are counted; a buyer in a cool-down may order again once fewer than the "
        "allowed number of cancellations fall within it.",
        1,
        720,
    ),
    # Limits for new accounts (AD-13) and guest checkout (C-07), D-108.
    #   The founder's choices of 24 November 2026: a guest always counts as a
    #   brand-new buyer and gets the strict caps below; a guest's goods are
    #   delivered to the door, never collected, until operations allow it.
    #   The founder's decision of 25 November 2026 (F-27, D-109): a signed-in
    #   account counts as brand-new for its first 30 days.
    #   PROVISIONAL (P-108-2 to P-108-5, D-108): every other value below is a
    #   business choice THE FOUNDER MUST CONFIRM OR CHANGE BEFORE MARKX GOES
    #   LIVE (`orders.service.place_order`, `place_guest_order`).
    SettingSpec(
        "risk.new_account_days",
        30,
        "int",
        "Days after it was created during which a signed-in account counts as brand-new and "
        "gets the new-buyer limits below (AD-13): 30, the founder's decision of 25 November "
        "2026 (F-27). 0 means no signed-in account does; a guest always counts as brand-new.",
        0,
        365,
    ),
    SettingSpec(
        "risk.new_account_max_order_value_santim",
        5_000_000,
        "int",
        "The largest order total, in santim, of somebody new whose phone number nobody has "
        "confirmed, with an account or without one (P-108-2; the founder's decision of 2 January "
        "2027, D-215).",
        100,
        10_000_000_000,
    ),
    SettingSpec(
        "risk.confirmed_max_order_value_santim",
        20_000_000,
        "int",
        "The largest order total, in santim, of somebody new who has confirmed the own phone "
        "number in Telegram, with the account or for this order (the founder's decision of 2 "
        "January 2027, D-215). orders.max_order_value_santim holds for everybody.",
        100,
        10_000_000_000,
    ),
    SettingSpec(
        "risk.new_account_max_open_orders",
        1,
        "int",
        "Orders that somebody new may have open at a time whose phone number nobody has "
        "confirmed (P-108-3). Whoever has confirmed it has as many as everybody else, "
        "orders.max_open_direct_orders (the founder's decision of 2 January 2027, D-215).",
        1,
        50,
    ),
    SettingSpec(
        "risk.refused_by_shops_to_look_at",
        3,
        "int",
        'A buyer from whom so many shops take no orders stands on the staff\'s page "Shut out" (the '
        "founder's words of 2 January 2027, D-216). By that alone nobody is shut out of [[brand]].",
        2,
        50,
    ),
    SettingSpec(
        "risk.buyers_refused_to_look_at",
        5,
        "int",
        "PROVISIONAL (P-216-5): a shop that took no more orders from so many buyers within 30 days "
        "stands on the same page.",
        2,
        500,
    ),
    SettingSpec(
        "guest_checkout.enabled",
        True,
        "bool",
        "People without Telegram, or anyone while Telegram is blocked, may order as a guest with "
        "a name, a delivery address and a phone number (C-07, the founder's decision). Switch it "
        "off to stop new guest orders; orders already placed carry on.",
    ),
    SettingSpec(
        "guest_checkout.shop_collection",
        True,
        "bool",
        "Somebody without an account may also pick up goods at the shop (the founder's decision of "
        "30 December 2026, D-182, in place of that of 24 November). Off: a guest has goods "
        "delivered only.",
    ),
    SettingSpec(
        "guest_checkout.max_open_orders_per_browser",
        3,
        "int",
        "PROVISIONAL (P-208-1): open orders with a phone number that nobody has confirmed, which one "
        "browser may have at a time, whichever numbers were typed there. Each number has its own, "
        "smaller limit beside it.",
        1,
        50,
    ),
    SettingSpec(
        "guest_checkout.max_open_orders_per_ip",
        200,
        "int",
        "PROVISIONAL (P-208-2): open orders with an unconfirmed number that may come from one network "
        "address in 24 hours. Phone companies let many phones share one address, so only something "
        "unusual may reach it. Whoever meets it confirms the number in Telegram with one press, and "
        "orders all the same.",
        1,
        10_000,
    ),
    SettingSpec(
        "guest_checkout.attempts_per_ip_per_hour",
        600,
        "int",
        "PROVISIONAL (P-208-3): such orders that one network address may try to place in an hour.",
        1,
        100_000,
    ),
    SettingSpec(
        "guest_checkout.cancellations_per_ip_per_day",
        60,
        "int",
        "PROVISIONAL (P-208-4): orders that buyers behind one network address may cancel in 24 hours "
        "before the next ones there have to confirm their number. One number, and one browser, has "
        "orders.cancellations_before_cooldown.",
        1,
        10_000,
    ),
    SettingSpec(
        "guest_checkout.waiting_pieces_per_ip_and_offer",
        100,
        "int",
        "PROVISIONAL (P-208-5): pieces of one product that may wait for the shop's answer from one "
        "network address. One number, and one browser, has orders.max_unconfirmed_units_per_offer.",
        1,
        100_000,
    ),
    SettingSpec(
        "guest_checkout.waiting_pieces_per_ip_and_shop",
        400,
        "int",
        "PROVISIONAL (P-208-5): the same for all products of one shop together.",
        1,
        100_000,
    ),
    # Seller performance (blueprint S-26; D-069)
    SettingSpec(
        "sellers.weekly_report_enabled",
        True,
        "bool",
        "Send every trading store its weekly performance message (S-26) after each "
        "week ends, Monday to Sunday in Addis Ababa time.",
    ),
    # Reviews (blueprint D.15, H.4; D-066)
    SettingSpec(
        "reviews.window_days",
        60,
        "int",
        "Days after a part completes during which its buyer may review it, and edit "
        "the review until the seller replies.",
        1,
        365,
    ),
    SettingSpec(
        "reviews.per_buyer_per_day",
        10,
        "int",
        "Reviews one buyer may write in a day (blueprint D.15: rate limits against fake reviews).",
        1,
        100,
    ),
    SettingSpec(
        "reviews.hold_after_same_seller",
        3,
        "int",
        "A buyer's review of a seller they already reviewed this many times in 30 days "
        "waits for staff before it is shown (a pattern check, D.15).",
        1,
        50,
    ),
    # Pictures (blueprint F.6, S-06, C-16; D-062)
    SettingSpec(
        "images.max_upload_bytes",
        8_000_000,
        "int",
        "Largest photo accepted for upload, in bytes. Phones compress before sending "
        "(S-06), so a real photo is far smaller.",
        100_000,
        25_000_000,
    ),
    SettingSpec(
        "images.max_catalogue_per_product",
        12,
        "int",
        "Catalogue pictures one product may have, not counting removed ones.",
        1,
        50,
    ),
    SettingSpec(
        "images.max_real_photos_per_seller",
        6,
        "int",
        "Real photos one seller may show on one product, not counting removed ones (D.5).",
        1,
        20,
    ),
    SettingSpec(
        "images.max_problem_photos_per_side",
        5,
        "int",
        "Evidence photos the buyer, and separately the seller, may add to one problem (C-16).",
        1,
        20,
    ),
    # Search (blueprint H.2: "throttles on search"; D-059)
    SettingSpec(
        "search.requests_per_ip_per_minute",
        600,  # PROVISIONAL (P-170-3): fifty phones behind one address, twelve each a minute
        "int",
        "Searches one network address may run per minute; more are refused for the rest "
        "of the minute (blueprint H.2, D-059).",
        10,
        100_000,
    ),
    SettingSpec(
        "search.suggestions_per_ip_per_minute",
        1_500,  # PROVISIONAL (P-170-3): the same fifty, thirty each
        "int",
        "Name suggestions one network address may ask for per minute, as a buyer types "
        "(blueprint H.2, D-059).",
        10,
        100_000,
    ),
    # Retention. PROVISIONAL (F-08, D-083): search logs 180 days, rate-limit
    # counters a day after their window; the job is `retention.prune`.
    #   The engineer's guess at the founder's request; THE FOUNDER MUST CONFIRM
    #   OR CHANGE BOTH BEFORE MARKX GOES LIVE.
    SettingSpec(
        "retention.search_queries_days",
        180,
        "int",
        "PROVISIONAL (F-08), to be confirmed before going live: days a search is kept for "
        "the zero-result report; a daily job deletes older ones.",
        30,
        3650,
    ),
    SettingSpec(
        "retention.rate_limit_counters_days",
        1,
        "int",
        "PROVISIONAL (F-08), to be confirmed before going live: days a rate-limit counter "
        "is kept after its window has ended; a daily job deletes older ones.",
        1,
        30,
    ),
    # PROVISIONAL (P-140-3, D-140): the founder's own number, named as provisional.
    SettingSpec(
        "retention.request_numbers_days",
        90,
        "int",
        "PROVISIONAL (P-140-3), to be confirmed before going live: days after staff's answer "
        "for which the phone number stays on a request for a product; a daily job takes it off.",
        1,
        365,
    ),
    # Sign-in
    SettingSpec(
        "auth.otp_per_phone_per_hour",
        5,
        "int",
        "Login codes one phone number may request per hour.",
        1,
        100,
    ),
    SettingSpec(
        "auth.otp_per_ip_per_hour",
        20,
        "int",
        "Login codes one network address may request per hour.",
        1,
        1000,
    ),
    SettingSpec(
        "auth.sms_daily_budget",
        500,
        "int",
        "SMS messages [[brand]] may send per day; sending stops when spent (blueprint D.2).",
        0,
        1_000_000,
    ),
    SettingSpec(
        "auth.otp_resend_cooldown_seconds",
        60,
        "int",
        "Seconds a phone number must wait before another login code is sent to it (D-089).",
        0,
        3600,
    ),
    # Sign-in with Telegram and the audit's sign-in findings M2, M3, M4
    # (D-101, decision SI-1). PROVISIONAL (P-101-1 to P-101-8, D-101): every
    # value below is the engineer's safe default, a business choice THE
    # FOUNDER MUST CONFIRM OR CHANGE BEFORE MARKX GOES LIVE.
    SettingSpec(
        "auth.telegram_ask_before_new_account",
        True,
        "bool",
        "When someone continues with Telegram and no [[brand]] account has that Telegram account, "
        "[[brand]] first asks: make a new account, or sign in with email and connect Telegram. "
        "Nothing is made until they choose. On: the founder's decision F-35 (D-120). Off makes "
        "the new account at once, as before D-120.",
    ),
    # D-202: whether the bot is prepared for it Telegram says itself (`inside/links.py`).
    SettingSpec(
        "telegram.open_inside",
        True,
        "bool",
        "Links in Telegram (in the bot, in a shop's price list and where something is shared "
        "there) open [[brand]] inside Telegram, once the bot is prepared for it at @BotFather. Off: "
        "they open the site in the browser. Links that were given before go on working (D-202).",
    ),
    # D-203: the one switch for everything that MarkX does on a phone by itself.
    SettingSpec(
        "phone.enabled",
        True,
        "bool",
        "[[brand]] on the phone itself: news without Telegram and without email for whoever says yes, "
        "an icon on the home screen with a window of its own, and pages that answer without a "
        "network. Off: no news go to phones, nothing of it is offered, and every phone takes it off "
        "by itself the next time it opens [[brand]] (D-203).",
    ),
    # D-204. The package and the fingerprint are public: every phone reads them.
    SettingSpec(
        "app.trusted",
        "",
        "str",
        "Which apps are [[brand]]'s own, one in a line: the name of the package, a space, and the "
        "SHA-256 fingerprint of the key that signed it. An app that stands here opens links to "
        "[[brand]], without a bar with the address above it. Google Play shows the line of the app "
        "in the store; a trial's stands where it was built (docs/runbooks/google-play.md). Empty: none (D-204).",
        None,
        1000,
    ),
    # F-36, decided by the founder (D-121): a phone number never connects
    # Telegram to an existing account; an invitation link made for the person
    # does. PROVISIONAL (P-121-1, D-121): how long a link lives is the
    # engineer's safe default, a business choice THE FOUNDER MUST CONFIRM OR
    # CHANGE BEFORE MARKX GOES LIVE.
    SettingSpec(
        "auth.invitation_link_hours",
        72,
        "int",
        "PROVISIONAL (P-121-1, P-127-2), to be confirmed before going live: hours an invitation "
        "link lives. A shop's owner or manager makes one for that shop's team, and a super "
        "administrator for [[brand]]'s staff; the person accepts it with their own account, and "
        "whoever made it confirms, all within these hours (F-37, D-127). The same hours hold for "
        "the older links of accounts made from a phone number before that (F-36, D-121), which "
        "work once, in Telegram, for the Telegram account that has the number.",
        1,
        336,
    ),
    SettingSpec(
        "auth.telegram_sign_in_minutes",
        10,
        "int",
        "PROVISIONAL (P-101-1), to be confirmed before going live: minutes a Telegram sign-in "
        "may take, from the moment the page shows the button until the browser is signed in. "
        "Each sign-in link works once.",
        2,
        30,
    ),
    SettingSpec(
        "auth.google_enabled",
        True,
        "bool",
        "Signing in with Google, beside email and Telegram. It stands on the pages only on a server "
        "that has the two words from Google. Off: no page offers it, nobody comes in with it, and "
        "every other way stays (D-205).",
    ),
    SettingSpec(
        "auth.google_minutes",
        15,
        "int",
        "PROVISIONAL (P-205-1): minutes a sign-in with Google may take, from the button until the "
        "person is signed in or has chosen.",
        5,
        60,
    ),
    SettingSpec(
        "auth.google_sign_ins_per_ip_per_hour",
        600,
        "int",
        "PROVISIONAL (P-208-7): sign-ins with Google one network address may start per hour. "
        "Generous, because many mobile customers share one address.",
        1,
        10_000,
    ),
    SettingSpec(
        "auth.telegram_sign_ins_per_ip_per_hour",
        600,
        "int",
        "PROVISIONAL (P-208-7): Telegram sign-ins one "
        "network address may start per hour. Generous, because many mobile customers share one "
        "address and a Telegram sign-in costs nothing to send.",
        1,
        10_000,
    ),
    SettingSpec(
        "auth.telegram_init_data_max_age_seconds",
        300,
        "int",
        "PROVISIONAL (P-101-3), to be confirmed before going live: seconds for which signed "
        "start-up data from the Telegram Mini App is accepted; each is accepted only once "
        "(audit M4).",
        60,
        3600,
    ),
    SettingSpec(
        "auth.staff_failures_before_lock",
        5,
        "int",
        "PROVISIONAL (P-101-4), to be confirmed before going live: failed staff sign-ins after "
        "which that staff account is locked FOR THE NETWORK ADDRESS THEY CAME FROM, so an "
        "outsider can lock out only themselves (audit M3).",
        1,
        100,
    ),
    SettingSpec(
        "auth.staff_lock_minutes",
        15,
        "int",
        "PROVISIONAL (P-101-4), to be confirmed before going live: minutes such a lock lasts.",
        1,
        1440,
    ),
    SettingSpec(
        "auth.staff_failure_alert_per_hour",
        10,
        "int",
        "PROVISIONAL (P-101-5), to be confirmed before going live: failed sign-ins on one staff "
        "account within an hour, from any addresses together, at which the founder is alerted.",
        1,
        1000,
    ),
    SettingSpec(
        "auth.sms_daily_share_per_phone_percent",
        2,
        "int",
        "PROVISIONAL (P-101-7), to be confirmed before going live: the largest share of the "
        "daily SMS budget, in percent, that codes to one phone number may use in a day "
        "(at least one message; audit M2).",
        1,
        100,
    ),
    SettingSpec(
        "auth.sms_daily_share_per_ip_percent",
        5,
        "int",
        "PROVISIONAL (P-101-7), to be confirmed before going live: the largest share of the "
        "daily SMS budget, in percent, that codes asked for from one network address may use "
        "in a day (audit M2).",
        1,
        100,
    ),
    SettingSpec(
        "auth.sms_daily_share_per_network_percent",
        10,
        "int",
        "PROVISIONAL (P-101-7), to be confirmed before going live: the largest share of the "
        "daily SMS budget, in percent, that codes asked for from one network (the same first "
        "three parts of an IPv4 address, or the same /64 of an IPv6 address) may use in a day "
        "(audit M2).",
        1,
        100,
    ),
    # D-119 (the founder's decision of 9 December 2026): email and password
    # for everyone, with limits like the other sign-ins' (per account, per
    # network address, per network).
    SettingSpec(
        "auth.password_min_length",
        10,
        "int",
        "PROVISIONAL (P-119-1), to be confirmed before going live: the fewest characters a "
        "password for signing in with an email address may have (staff passwords keep "
        "their own minimum of 12).",
        8,
        64,
    ),
    SettingSpec(
        "auth.password_failures_before_pause",
        5,
        "int",
        "PROVISIONAL (P-119-2), to be confirmed before going live: wrong passwords for one "
        "email address from one network address, after which that address waits "
        "auth.password_pause_minutes before trying that email address again. An unknown "
        "email address counts the same, so the answer never says whether it has an account.",
        1,
        100,
    ),
    SettingSpec(
        "auth.password_pause_minutes",
        15,
        "int",
        "PROVISIONAL (P-119-3), to be confirmed before going live: minutes such a pause lasts.",
        1,
        1440,
    ),
    SettingSpec(
        "auth.password_failures_per_account_per_hour",
        20,
        "int",
        "PROVISIONAL (P-119-4), to be confirmed before going live: wrong passwords for one "
        "email address within an hour, from all addresses together, after which new tries "
        "for that email address slow down: each network may try it once every "
        "auth.sign_in_slow_seconds. It never locks anyone out: a browser that has signed in "
        "to the account before is not slowed, and a valid recovery code always works.",
        1,
        1000,
    ),
    SettingSpec(
        "auth.password_attempts_per_ip_per_hour",
        300,
        "int",
        "PROVISIONAL (P-208-7): wrong passwords from one "
        "network address in an hour, whatever the email address; a right password uses up "
        "nothing (D-192). The same number holds for new accounts and recovery codes together, "
        "right or wrong, which are counted apart (P-192-1).",
        1,
        10000,
    ),
    SettingSpec(
        "auth.password_attempts_per_network_per_hour",
        1_500,
        "int",
        "PROVISIONAL (P-208-7): the same from one network "
        "(the same first three parts of an IPv4 address, or the same /64 of an IPv6 "
        "address) in an hour.",
        1,
        100000,
    ),
    SettingSpec(
        "auth.registrations_per_ip_per_hour",
        300,
        "int",
        "PROVISIONAL (P-208-7): new accounts made with an "
        "email address from one network address in an hour.",
        1,
        10000,
    ),
    SettingSpec(
        "auth.recovery_code_minutes",
        1440,
        "int",
        "PROVISIONAL (P-119-8), to be confirmed before going live: minutes a recovery code "
        "made by [[brand]] staff keeps working once its waiting period "
        "(auth.recovery_wait_hours) has passed.",
        60,
        10080,
    ),
    # The fixes of the review of pull request #27 (D-119): strangers lock out
    # only the place they try from (D1), and staff recovery waits (D2).
    SettingSpec(
        "auth.password_failures_per_network",
        10,
        "int",
        "PROVISIONAL (P-119-13), to be confirmed before going live: wrong passwords for one "
        "email address from one network (the same first three parts of an IPv4 address, or "
        "the same /64 of an IPv6 address), after which that network waits "
        "auth.password_pause_minutes before trying that email address again. A browser that "
        "has signed in to the account before is not stopped by it.",
        1,
        1000,
    ),
    SettingSpec(
        "auth.sign_in_slow_seconds",
        60,
        "int",
        "PROVISIONAL (P-119-14), to be confirmed before going live: while many wrong "
        "passwords or SMS codes are tried for one account "
        "(auth.password_failures_per_account_per_hour, "
        "auth.otp_failures_per_number_per_hour), each network may try that account once in "
        "this many seconds. A browser that has signed in to the account before is never "
        "slowed.",
        10,
        3600,
    ),
    SettingSpec(
        "auth.known_browser_days",
        365,
        "int",
        "PROVISIONAL (P-119-15), to be confirmed before going live: days a browser stays "
        "known to an account after its last successful sign-in there. Other people's wrong "
        "attempts never lock a known browser out.",
        30,
        730,
    ),
    SettingSpec(
        "auth.otp_failures_per_network",
        10,
        "int",
        "PROVISIONAL (P-119-16), to be confirmed before going live: wrong SMS codes for one "
        "phone number from one network within 15 minutes, after which that network waits 15 "
        "minutes before trying that number again. Other networks, and a browser that has "
        "signed in to the account before, are not stopped.",
        1,
        1000,
    ),
    SettingSpec(
        "auth.otp_failures_per_number_per_hour",
        20,
        "int",
        "PROVISIONAL (P-119-17), to be confirmed before going live: wrong SMS codes for one "
        "phone number within an hour, from all addresses together, after which new tries for "
        "that number slow down (auth.sign_in_slow_seconds). Nobody is locked out by them.",
        1,
        1000,
    ),
    SettingSpec(
        "auth.recovery_wait_hours",
        48,
        "int",
        "PROVISIONAL (P-119-19), to be confirmed before going live: hours after [[brand]] staff "
        "make a recovery code before it works (the founder chose 48). Meanwhile the account "
        "shows a warning, and the owner signing in cancels the code.",
        24,
        336,
    ),
    SettingSpec(
        "auth.recovery_telegram_block_days",
        7,
        "int",
        "PROVISIONAL (P-119-20), to be confirmed before going live: days after a recovery "
        "with a code from [[brand]] staff during which the account cannot connect a Telegram "
        "account (the founder chose 7).",
        1,
        90,
    ),
    # Email (D-122): only while the server's four email settings are set. The
    # founder asked for limits per address, account and network and a daily
    # total under 400; the numbers are the engineer's safe defaults.
    # PROVISIONAL (P-122-n): THE FOUNDER MUST CONFIRM OR CHANGE THEM BEFORE
    # MARKX GOES LIVE.
    SettingSpec(
        "email.daily_total",
        399,
        "int",
        "PROVISIONAL (P-122-1), to be confirmed before going live: emails [[brand]] may send in any "
        "24 hours, all kinds and test emails together. With Gmail never 400 or more (the founder's "
        "rule; the mailbox's own limit is higher). With another mail service as many as it allows "
        "you: the parts for confirmations, notices and news of orders then grow in the same "
        "measure (D-197). 0 stops all email.",
        0,
        MOST_A_DAY,
    ),
    SettingSpec(
        "email.reply_to",
        "",
        "str",
        "The email address to which people's answers to [[brand]]'s emails go: one that somebody "
        "reads. Empty: to the address that the emails come from (D-197).",
        maximum=254,
    ),
    SettingSpec(
        "email.daily_confirmations",
        300,
        "int",
        "PROVISIONAL (P-122-2), to be confirmed before going live: of those emails, how many may "
        "confirm an email address: a part of 399, which grows with a higher total. The rest stays "
        "free for people who forgot their password. "
        "Always fewer than all of them less the part for news of orders, the notices and a "
        "part for forgotten passwords (D-166).",
        0,
        399,
    ),
    SettingSpec(
        "email.daily_notices",
        50,
        "int",
        "PROVISIONAL (P-130-4), to be confirmed before going live: of those emails, how many may "
        "tell people that something changed on their account (Telegram connected, a new "
        "password, an email address). The warning about a recovery code made by staff is not "
        "held by this number, only by the total. It is a part of 399, which grows with a higher "
        "total.",
        0,
        399,
    ),
    SettingSpec(
        "email.daily_order_news",
        120,
        "int",
        "PROVISIONAL (P-166-1), to be confirmed before going live: of those emails, how many may "
        "bring news of an order to people whom no message in Telegram reaches; never more than a "
        "third of all. New accounts leave this part free. It is a part of 399, which grows with a "
        "higher total. 0: no news of orders goes by email.",
        0,
        399,
    ),
    SettingSpec(
        "auth.email_requests_per_ip_per_hour",
        150,
        "int",
        "PROVISIONAL (P-208-7): requests for an email "
        "(\u201cForgot password?\u201d, confirming an address, new accounts) from one network address "
        "in an hour, whether or not an account has the address. People who are signed in, and "
        "browsers that have signed in to the account before, are counted apart.",
        1,
        1000,
    ),
    SettingSpec(
        "auth.email_requests_per_network_per_day",
        60,
        "int",
        "PROVISIONAL (P-208-7): links to a new password asked for from one network "
        "(the same first three parts of an IPv4 address, or the same /64 of an IPv6 address) "
        "in any 24 hours. Beside them new accounts and orders of guests there have 150 together, and "
        "people who are signed in, or whose browser has signed in to the account before, 50 a day; "
        "after those they count here too. All of it stays below four fifths of the emails of a day.",
        1,
        10000,
    ),
    SettingSpec(
        "auth.email_per_address_per_hour",
        5,
        "int",
        "PROVISIONAL (P-122-4), to be confirmed before going live: links to choose a new "
        "password asked for with one email address in an hour, from everywhere together. One "
        "network may ask for 3 of them; a browser that has signed in to the account before has "
        "3 of its own. Links that confirm an address are counted apart, in the same way, for "
        "each inbox, and the inbox's main account always keeps 3 of its own.",
        1,
        100,
    ),
    SettingSpec(
        "auth.email_per_address_per_day",
        10,
        "int",
        "PROVISIONAL (P-122-4), to be confirmed before going live: the same in a day. One "
        "network may ask for 5 of them; a browser that has signed in to the account before has "
        "5 of its own, and so has an inbox's main account for links that confirm its address.",
        1,
        100,
    ),
    SettingSpec(
        "auth.email_per_account_per_day",
        20,
        "int",
        "PROVISIONAL (P-122-5), to be confirmed before going live: emails [[brand]] sends one "
        "account in any 24 hours, whoever asked for them. A browser that has signed in to the "
        "account before may still get 5 more.",
        1,
        100,
    ),
    SettingSpec(
        "auth.email_reset_minutes",
        30,
        "int",
        "PROVISIONAL (P-122-8), to be confirmed before going live: minutes a link to choose a "
        "new password works, once (30, as a sign-in with Telegram proves who someone is for 30 "
        "minutes, D-119).",
        10,
        120,
    ),
    SettingSpec(
        "auth.email_reset_telegram_block_days",
        7,
        "int",
        "PROVISIONAL (P-122-9), to be confirmed before going live: days after a new password "
        "was chosen with a link by email during which the account cannot connect a Telegram "
        "account, as after a code from [[brand]] staff (P-119-20). As long, a new password or a "
        "new address has to stand before a Telegram account is taken off for good (D-135). "
        "0 switches both waits off.",
        0,
        30,
    ),
    SettingSpec(
        "auth.email_confirm_hours",
        24,
        "int",
        "PROVISIONAL (P-122-10), to be confirmed before going live: hours a link that confirms "
        "an email address works, once.",
        2,
        72,
    ),
    SettingSpec(
        "sms.failure_alert_percent",
        20,
        "int",
        "Share of the last hour's SMS that failed or went unconfirmed, in percent, at which "
        "the founder is alerted (D-089).",
        1,
        100,
    ),
    SettingSpec(
        "sms.failure_alert_min_messages",
        5,
        "int",
        "SMS attempts the last hour must hold before the failure share is judged (D-089).",
        1,
        10_000,
    ),
    SettingSpec(
        "sms.unfinished_alert_minutes",
        15,
        "int",
        "Minutes an SMS may wait without a final status before the founder is alerted (D-089).",
        1,
        1440,
    ),
    # Notifications (D-092). SMS for notifications is OFF until the founder
    # chooses a provider and approves what it costs (N-1); its budget is its
    # own, so order alerts can never use up the sign-in codes' budget.
    SettingSpec(
        "notifications.sms_enabled",
        False,
        "bool",
        "Send order notifications by SMS as well as in the app. Off until the founder chooses "
        "a channel and approves the cost (N-1, D-092).",
    ),
    SettingSpec(
        "notifications.sms_only_without_telegram",
        True,
        "bool",
        "When notification SMS is on, send it only to people Telegram cannot reach: not "
        "linked, or no Telegram provider configured (D-092).",
    ),
    SettingSpec(
        "notifications.sms_daily_budget",
        200,
        "int",
        "Notification SMS [[brand]] may send per day, separate from the sign-in codes' budget; "
        "sending stops when spent (D-092).",
        0,
        1_000_000,
    ),
    SettingSpec(
        "notifications.sms_per_person_per_hour",
        6,
        "int",
        "Notification SMS one person may receive per hour (D-092).",
        1,
        100,
    ),
    SettingSpec(
        "notifications.sms_cooldown_seconds",
        120,
        "int",
        "Seconds between two notification SMS to the same number; one that comes sooner is "
        "skipped, the in-app message stays (D-092).",
        0,
        3600,
    ),
    SettingSpec(
        "notifications.failure_alert_min",
        3,
        "int",
        "Notifications that failed or went unconfirmed on an outside channel in the last hour "
        "at which the founder is alerted (D-092).",
        1,
        10_000,
    ),
    SettingSpec(
        "notifications.stale_alert_minutes",
        30,
        "int",
        "Minutes a notification may wait half-sent before the founder is alerted (D-092).",
        5,
        1440,
    ),
    SettingSpec(
        "orders.response_reminder_minutes",
        10,
        "int",
        "Minutes before an unanswered order's deadline at which its shop is reminded, once "
        "(D-092).",
        1,
        720,
    ),
    SettingSpec(
        "orders.not_sent_after_hours",
        24,
        "int",
        "PROVISIONAL (P-165-1, D-165): hours after which an order that its shop accepted and has "
        'not sent stands under "Needs somebody" on the orders desk.',
        1,
        720,
    ),
    SettingSpec(
        "orders.not_paid_after_hours",
        24,
        "int",
        "PROVISIONAL (P-165-2, D-165): hours after the handover after which an order without a "
        'payment written down stands under "Needs somebody" on the orders desk.',
        1,
        720,
    ),
    SettingSpec(
        "staff.order_news",
        True,
        "bool",
        "PROVISIONAL (P-165-4, D-165): the super administrator hears of every order in Telegram "
        "until the first goal of delivered and paid orders is reached; afterwards only of what "
        "needs somebody. Off: nothing about single orders.",
    ),
    # Trust
    SettingSpec(
        "disputes.decision_due_hours",
        48,
        "int",
        "Hours within which staff decide a problem case (blueprint D.17).",
        1,
        720,
    ),
    # Help (D-118). PROVISIONAL (P-118-1): empty until the founder fills it in.
    #   THE FOUNDER MUST CONFIRM OR CHANGE IT BEFORE MARKX GOES LIVE.
    SettingSpec(
        "support.contact",
        "",
        "str",
        "PROVISIONAL (P-118-1), to be confirmed before going live: how people reach [[brand]] for "
        "help, shown on the Help page (for example [[brand]]'s Telegram username or phone number). "
        "Empty until the founder fills it in; the Help page then says it is not published yet.",
        None,
        300,
    ),
    # Payments
    SettingSpec(
        "payments.protected_enabled",
        False,
        "bool",
        "Protected checkout through a licensed provider. Release 2; needs Gate C.",
    ),
    # MarkX's monthly bill to each shop (D-116). PROVISIONAL (P-116-3, P-116-4):
    # THE FOUNDER MUST CONFIRM OR CHANGE THEM BEFORE MARKX GOES LIVE.
    SettingSpec(
        "billing.markx_payment_details",
        "",
        "str",
        "Where shops pay [[brand]]'s monthly bill: [[brand]]'s own telebirr number or bank account, "
        "a line for each way to pay, shown on every bill and in its email. Empty until the founder fills it in.",
        None,
        300,
    ),
    SettingSpec(
        "billing.due_days",
        14,
        "int",
        "Days a shop has to pay a monthly bill once it is sent; a reminder goes on the due day "
        "(D-116).",
        1,
        60,
    ),
    SettingSpec(
        "billing.pause_after_days",
        7,
        "int",
        "Days after a bill's due day before an unpaid bill pauses the shop's new orders, until "
        "the payment is recorded (D-116).",
        1,
        90,
    ),
    # Founding shops' free months (D-117; the founder's decision F-34): 3
    # months, then the normal fee. PROVISIONAL (P-117-1): the founding period
    # ends on 31 March 2027. PROVISIONAL (P-117-3): a change of either setting
    # applies to shops approved afterwards; no shop's free months ever move.
    # PROVISIONAL (P-117-4): at most 12 months.
    #   THE FOUNDER MUST CONFIRM OR CHANGE THEM BEFORE MARKX GOES LIVE.
    SettingSpec(
        "billing.founding_period_ends",
        "2027-03-31",
        "date",
        "The last day of [[brand]]'s founding period, Addis Ababa time: a shop approved on or before "
        "it is a founding shop and pays no [[brand]] fee on sales completed in its free months "
        "(D-117). A change applies to shops approved afterwards.",
    ),
    SettingSpec(
        "billing.founding_free_months",
        3,
        "int",
        "Months without [[brand]]'s fee for a founding shop, counted from its approval: sales "
        "completed in them cost nothing, later ones pay the normal fee (D-117). 0 gives no free "
        "months. A change applies to shops approved afterwards.",
        0,
        12,
    ),
)
# The same, with the name of the marketplace in the descriptions (D-196).
_SPECS = named(_WRITTEN)

SETTINGS: dict[str, SettingSpec] = {spec.key: spec for spec in _SPECS}


def _coerce(spec: SettingSpec, value: Any) -> bool | int | str:
    if spec.kind == "bool":
        if not isinstance(value, bool):
            raise ValidationFailed("setting_invalid", f"{spec.key} must be true or false")
        return value
    if spec.kind == "int":
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValidationFailed("setting_invalid", f"{spec.key} must be a whole number")
        if spec.minimum is not None and value < spec.minimum:
            raise ValidationFailed("setting_invalid", f"{spec.key} must be at least {spec.minimum}")
        if spec.maximum is not None and value > spec.maximum:
            raise ValidationFailed("setting_invalid", f"{spec.key} must be at most {spec.maximum}")
        return value
    if spec.kind == "date":
        return _coerce_day(spec, value)
    if not isinstance(value, str):
        raise ValidationFailed("setting_invalid", f"{spec.key} must be text")
    if spec.maximum is not None and len(value) > spec.maximum:
        raise ValidationFailed(
            "setting_invalid", f"{spec.key} must be at most {spec.maximum} characters"
        )
    return value


def _coerce_day(spec: SettingSpec, value: Any) -> str:
    """One real day, written as "2027-03-31" (D-117); kept in that form."""
    if not isinstance(value, str) or not _ISO_DAY.fullmatch(value):
        raise ValidationFailed("setting_invalid", f"{spec.key} must be a day, like 2027-03-31")
    try:
        day = date.fromisoformat(value)
    except ValueError:
        raise ValidationFailed("setting_invalid", f"{spec.key} must be a real day") from None
    if not EARLIEST_DAY <= day <= LATEST_DAY:
        raise ValidationFailed(
            "setting_invalid",
            f"{spec.key} must be a day from {EARLIEST_DAY.isoformat()} to {LATEST_DAY.isoformat()}",
        )
    return day.isoformat()


_KEPT = "markx_settings"


def _stored(db: Session) -> dict[str, Any]:
    """Every value that staff have set, read once for a transaction and not once for each setting
    (D-170): a search asks for eight of them, and what is not set was looked for each time."""
    kept = db.info.get(_KEPT)
    if kept is None or kept[0] is not db.get_transaction():
        rows = db.execute(select(Setting.key, Setting.value)).all()
        kept = (db.get_transaction(), {row.key: row.value for row in rows})
        db.info[_KEPT] = kept
    values: dict[str, Any] = kept[1]
    return values


def get_setting(db: Session, key: str) -> bool | int | str:
    spec = SETTINGS.get(key)
    if spec is None:
        raise KeyError(f"unknown setting {key!r}")
    stored = _stored(db)
    if key not in stored:
        return spec.default
    try:
        return _coerce(spec, stored[key])
    except ValidationFailed:
        # A hand-edited bad value must not take the site down; fall back.
        return spec.default


def get_int(db: Session, key: str) -> int:
    value = get_setting(db, key)
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError(f"setting {key!r} is not a whole number")
    return value


def get_date(db: Session, key: str) -> date:
    value = get_setting(db, key)
    if SETTINGS[key].kind != "date" or not isinstance(value, str):
        raise TypeError(f"setting {key!r} is not a day")
    return date.fromisoformat(value)


def get_text(db: Session, key: str) -> str:
    value = get_setting(db, key)
    if SETTINGS[key].kind != "str" or not isinstance(value, str):
        raise TypeError(f"setting {key!r} is not a text")
    return value.strip()


def get_bool(db: Session, key: str) -> bool:
    value = get_setting(db, key)
    if not isinstance(value, bool):
        raise TypeError(f"setting {key!r} is not a switch")
    return value


def set_setting(db: Session, key: str, value: Any) -> tuple[Any, Any]:
    """Store a new value. Returns (before, after) for the audit log."""
    spec = SETTINGS.get(key)
    if spec is None:
        raise NotFound("setting_not_found", f"no setting named {key}")
    new_value = _coerce(spec, value)
    _fits_the_mail(key, new_value)
    if key == "app.trusted" and own_apps(str(new_value)) is None:
        raise ValidationFailed(
            "setting_invalid",
            "Each line: the name of the package, a space, and 32 pairs of signs with a colon between.",
        )
    before = get_setting(db, key)
    row = db.get(Setting, key)
    if row is None:
        db.add(Setting(key=key, value=new_value, description=spec.description))
    else:
        row.value = new_value
    db.flush()
    db.info.pop(_KEPT, None)
    return before, new_value


def is_an_address(value: str) -> bool:
    """One email address and nothing beside it, or nothing at all."""
    value = value.strip()
    if not value:
        return True
    if _ONE_ADDRESS.fullmatch(value) is None:
        return False
    try:  # what writes the line into the email has the last word: it knows more rules
        Address(addr_spec=value)
    except (ValueError, HeaderParseError):
        return False
    return True


_AN_APP = re.compile(
    r"(?P<package>[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+) +(?P<print>([0-9A-Fa-f]{2}:){31}[0-9A-Fa-f]{2})"
)


def own_apps(said: str) -> dict[str, list[str]] | None:
    """The fingerprints of each package, or None where a line says something else (D-204)."""
    found: dict[str, list[str]] = {}
    for line in filter(None, (one.strip() for one in said.splitlines())):
        app = _AN_APP.fullmatch(line)
        if app is None:
            return None
        found.setdefault(app["package"], []).append(app["print"].upper())
    return found


def _fits_the_mail(key: str, value: bool | int | str) -> None:
    """What only makes sense together with the mail service (D-197). Staff are told in their own
    words before (`admin/service.py`)."""
    if key == "email.daily_total" and int(value) > most_emails_a_day():
        raise ValidationFailed(
            "setting_invalid",
            f"With Gmail at most {GMAIL_A_DAY} emails a day. For more, set another mail service first.",
        )
    if key == "email.reply_to" and not is_an_address(str(value)):
        raise ValidationFailed("setting_invalid", "This is not one email address.")


def list_settings(db: Session) -> list[dict[str, Any]]:
    stored = {row.key: row.value for row in db.query(Setting).all()}
    return [
        {
            "key": spec.key,
            "kind": spec.kind,
            "description": spec.description,
            "description_am": DESCRIPTIONS_AM[spec.key],
            "default": spec.default,
            "value": get_setting(db, spec.key),
            "is_overridden": spec.key in stored,
        }
        for spec in _SPECS
    ]
