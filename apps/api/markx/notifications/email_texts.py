"""What MarkX's emails say (D-122), in English and in Amharic.

Every email but the news of an order (D-166, `order_email`) carries both languages, the one of
the page the person was on first, as plain text and as HTML that say the same. Each language's link
opens that language's page. No picture, no tracking, nothing loaded from
anywhere. Nothing a person typed is ever in an email MarkX sends, not even
the name on the account: otherwise anyone could make MarkX send their own
words to an address that is not theirs. The only text from outside this file
is MarkX's support contact (the setting `support.contact`), written by staff;
a shop's own news of an order also names the shop's own products.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from html import escape
from typing import Any

from markx.core.brand import A_BRAND, BRAND, BRAND_AM, named
from markx.core.ethiopian import date_in_words
from markx.notifications import (
    application_texts,
    order_email_texts,
    question_texts,
    shop_texts,
    staff_texts,
)
from markx.notifications.email import OutgoingEmail

LANGUAGES = ("en", "am")
# MarkX's white and green (apps/web/src/lib/theme.ts).
_GREEN = "#11694e"
_INK = "#10251c"
_SOFT = "#4f5f57"


@dataclass(frozen=True, slots=True)
class _Words:
    """One email in one language. `button` is the link's own words."""

    subject: str
    before: tuple[str, ...]
    button: str | None = None
    after: tuple[str, ...] = ()


# In every email, so people learn what a false one looks like.
_NEVER = named(
    {
        "en": "[[brand]] never asks for your password by email.",
        "am": "[[brand:am]] የይለፍ ቃልዎን በኢሜይል ፈጽሞ አይጠይቅም።",
    }
)
_SUPPORT = named({"en": "[[brand]] support: {contact}", "am": "የ[[brand:am]] ድጋፍ፦ {contact}"})
# While `support.contact` is empty: the Help page, which says so too.
_HELP_PAGE = {"en": "Help: {url}", "am": "እርዳታ፦ {url}"}
_COPY = {
    "en": "If the button does not work, copy this address into your browser:",
    "am": "ቁልፉ ካልሠራ ይህን አድራሻ ቀድተው በአሳሽዎ ይክፈቱ፦",
}


def _hours(count: int, language: str) -> str:
    return f"{count} ሰዓት" if language == "am" else f"{count} hour{'' if count == 1 else 's'}"


def _minutes(count: int, language: str) -> str:
    return f"{count} ደቂቃ" if language == "am" else f"{count} minute{'' if count == 1 else 's'}"


def _confirm_words(language: str, hours: int, recovers: bool, corrected: bool) -> _Words:
    lives = _hours(hours, language)
    # Where the link works. A corrected address signs nobody in before it is
    # confirmed (D-128). The one that does is not named: whoever reads this
    # has not shown yet that they are the person.
    where = {
        "en": (
            f"It works only while you are signed in to the {BRAND} account whose address you "
            "corrected. This address does not sign you in yet: sign in with the one you used "
            "until now."
            if corrected
            else f"It works only while you are signed in to the {BRAND} account that has this "
            f"address; if you are not, {BRAND} asks you to sign in first."
        ),
        "am": (
            f"የሚሠራውም አድራሻውን ባስተካከሉበት የ{BRAND_AM} መለያ ገብተው ሳሉ ብቻ ነው። ይህ አድራሻ ገና "
            "አያስገባም፤ እስካሁን በተጠቀሙበት አድራሻ ይግቡ።"
            if corrected
            else f"የሚሠራውም ይህ አድራሻ ባለበት የ{BRAND_AM} መለያ ገብተው ሳሉ ብቻ ነው፤ ካልገቡ {BRAND_AM} መጀመሪያ እንዲገቡ ይጠይቅዎታል።"
        ),
    }[language]
    # What a confirmed address is good for. Not for staff: their password is
    # never chosen by email (P-119-10).
    good_for = (
        {
            "en": (
                f"Once the address is confirmed, {BRAND} can email you a link to choose a new "
                "password if you ever forget yours.",
            ),
            "am": (
                f"አድራሻው ከተረጋገጠ በኋላ የይለፍ ቃልዎን ቢረሱ፣ አዲስ የሚመርጡበትን ሊንክ {BRAND_AM} በኢሜይል ሊልክልዎ ይችላል።",
            ),
        }[language]
        if recovers
        else ()
    )
    if language == "am":
        return _Words(
            subject="የኢሜይል አድራሻዎን ያረጋግጡ",
            before=("ይህ የኢሜይል አድራሻ የእርስዎ መሆኑን እባክዎ ያረጋግጡ።",),
            button="አድራሻዬን አረጋግጥ",
            after=(
                f"ሊንኩ የሚሠራው አንድ ጊዜ ብቻ፣ ለ{lives} ነው። {where}",
                *good_for,
                f"ይህን አድራሻ ለ{BRAND_AM} የሰጡት እርስዎ ካልሆኑ ይህን ኢሜይል ችላ ይበሉት፤ አድራሻው ሳይረጋገጥ ይቆያል።",
            ),
        )
    return _Words(
        subject="Confirm your email address",
        before=("Please confirm that this email address is yours.",),
        button="Confirm my address",
        after=(
            f"The link works once, for {lives}. {where}",
            *good_for,
            f"If you did not give {BRAND} this address, ignore this email: the address stays "
            "unconfirmed.",
        ),
    )


def _reset_words(language: str, minutes: int, confirmed: bool) -> _Words:
    lives = _minutes(minutes, language)
    # Nobody has confirmed the address yet: whoever reads this may never have
    # heard of the account (D-131).
    unconfirmed: dict[str, tuple[str, ...]] = {
        "en": (
            "Nobody has confirmed yet that this address is theirs. If you choose a new password, "
            f"{BRAND} takes it as yours, and whoever typed it before is signed out. If you never "
            f"made {A_BRAND} account, somebody typed your address, perhaps by mistake.",
        ),
        "am": (
            (
                f"ይህ አድራሻ የራሱ መሆኑን እስካሁን ማንም አላረጋገጠም። አዲስ የይለፍ ቃል ከመረጡ {BRAND_AM} አድራሻውን የእርስዎ አድርጎ ይይዛል፤ "
                f"ከዚህ በፊት የጻፈው ሰውም ከመለያው ይወጣል። የ{BRAND_AM} መለያ ፈጥረው የማያውቁ ከሆነ፣ ሌላ ሰው ምናልባት በስህተት አድራሻዎን "
                "ጽፎታል።"
            ),
        ),
    }
    unknown = () if confirmed else unconfirmed[language]
    if language == "am":
        return _Words(
            subject="አዲስ የይለፍ ቃል ይምረጡ",
            before=(
                f"ይህ የኢሜይል አድራሻ ላለው የ{BRAND_AM} መለያ አዲስ የይለፍ ቃል ለመምረጥ ተጠይቋል። የጠየቁት እርስዎ "
                "ከሆኑ ይህን ሊንክ ይክፈቱ።",
            ),
            button="አዲስ የይለፍ ቃል ምረጥ",
            after=(
                f"ሊንኩ የሚሠራው አንድ ጊዜ ብቻ፣ ለ{lives} ነው። አዲስ የይለፍ ቃል ሲመርጡ በዚያው አሳሽ ይገባሉ፤ "
                "በሌሎች ስልኮችና ኮምፒውተሮች ሁሉ ግን ከመለያዎ ይወጣሉ።",
                *unknown,
                "የጠየቁት እርስዎ ካልሆኑ ይህን ኢሜይል ችላ ይበሉት፤ የይለፍ ቃልዎ እንዳለ ይቆያል። ኢሜይልዎን ሌላ ሰው "
                "ሊያነብ ይችላል ብለው ካሰቡ፣ በመለያ ገጽዎ የይለፍ ቃልዎን ይቀይሩ፤ ያኔ ይህ ሊንክ መሥራት ያቆማል።"
                if confirmed
                else "የጠየቁት እርስዎ ካልሆኑ ይህን ኢሜይል ችላ ይበሉት፦ ምንም አይቀየርም።",
                f"ይህን ሊንክ ለማንም አይስጡ፣ ለ{BRAND_AM} ሰራተኞችም ቢሆን።",
            ),
        )
    return _Words(
        subject="Choose a new password",
        before=(
            f"Someone asked to choose a new password for the {BRAND} account that has this email "
            "address. If it was you, open this link.",
        ),
        button="Choose a new password",
        after=(
            f"The link works once, for {lives}. Choosing a new password signs you in there and "
            "signs you out on every other phone and computer.",
            *unknown,
            "If it was not you, ignore this email: your password stays as it is. If someone else "
            "may be able to read your email, change your password on your account page: this link "
            "then stops working."
            if confirmed
            else "If it was not you, ignore this email: nothing changes.",
            f"Never give this link to anyone, not even to {BRAND} staff.",
        ),
    )


# What changed on an account, told to its owner (D-130). None names a person,
# an order or the other address: the reader may not be the account's owner.
_NOTICE_WORDS: dict[str, dict[str, _Words]] = named(
    {
        "seller.payment_details_changed": {
            "en": _Words(
                subject="Where your buyers pay you was changed",
                before=(
                    "Where the buyers of your shop’s digital products pay you was just written or "
                    "changed on [[brand]].",
                    "If it was you, there is nothing to do.",
                    "If it was not you: correct it in your Seller centre under “Where buyers pay "
                    "you”, change your password, sign out on every device, and contact [[brand]] support "
                    "at once.",
                ),
                button="Open sign-in and security",
            ),
            "am": _Words(
                subject="ገዢዎች የሚከፍሉዎት ቦታ ተቀይሯል",
                before=(
                    "የሱቅዎ ዲጂታል ዕቃዎች ገዢዎች የሚከፍሉዎት ቦታ አሁን በ[[brand:am]] ላይ ተጽፏል ወይም ተቀይሯል።",
                    "እርስዎ ከሆኑ ምንም ማድረግ አያስፈልግዎትም።",
                    (
                        "እርስዎ ካልሆኑ፦ በሻጭ ማዕከልዎ «ገዢዎች የሚከፍሉዎት ቦታ» ውስጥ ያስተካክሉት፣ የይለፍ ቃልዎን ይቀይሩ፣ በሁሉም መሣሪያዎች "
                        "ይውጡ፣ ወዲያውኑም የ[[brand:am]] ድጋፍን ያነጋግሩ።"
                    ),
                ),
                button="መግቢያና ደህንነትን ክፈት",
            ),
        },
        "auth.telegram_connected": {
            "en": _Words(
                subject="Telegram was connected to your account",
                before=(
                    "A Telegram account was just connected to your [[brand]] account. It can sign in to "
                    "your account, and your [[brand]] messages also go there.",
                    "If it was you, there is nothing to do.",
                    "If it was not you: change your password, sign out on every device, and contact "
                    "[[brand]] support at once. “Disconnect Telegram” alone is not enough: that Telegram "
                    "account could still sign in.",
                ),
                button="Open sign-in and security",
            ),
            "am": _Words(
                subject="ቴሌግራም ከመለያዎ ጋር ተገናኝቷል",
                before=(
                    "አንድ የቴሌግራም መለያ አሁን ከ[[brand:am]] መለያዎ ጋር ተገናኝቷል። በእሱ ወደ መለያዎ መግባት ይቻላል፤ "
                    "የ[[brand:am]] መልዕክቶችዎም ወደዚያ ይላካሉ።",
                    "ያገናኙት እርስዎ ከሆኑ ምንም ማድረግ አያስፈልግዎትም።",
                    (
                        "እርስዎ ካልሆኑ፦ የይለፍ ቃልዎን ይቀይሩ፣ በሁሉም መሣሪያዎች ይውጡ፣ ወዲያውኑም የ[[brand:am]] ድጋፍን ያነጋግሩ። «ቴሌግራምን "
                        "አቋርጥ» ብቻውን በቂ አይደለም፤ ያ የቴሌግራም መለያ አሁንም መግባት ይችላል።"
                    ),
                ),
                button="መግቢያና ደህንነትን ክፈት",
            ),
        },
        "auth.email_added": {
            "en": _Words(
                subject="An email address was added to your account",
                before=(
                    "An email address and a password were just added to your [[brand]] account. They can "
                    "sign in to it.",
                    "If it was you, there is nothing to do.",
                    "If it was not you: sign out on every device and contact [[brand]] support at once.",
                ),
                button="Open sign-in and security",
            ),
            "am": _Words(
                subject="የኢሜይል አድራሻ ወደ መለያዎ ተጨምሯል",
                before=(
                    "የኢሜይል አድራሻና የይለፍ ቃል አሁን ወደ [[brand:am]] መለያዎ ተጨምረዋል። በእነሱ ወደ መለያዎ መግባት ይቻላል።",
                    "የጨመሩት እርስዎ ከሆኑ ምንም ማድረግ አያስፈልግዎትም።",
                    "እርስዎ ካልሆኑ፦ በሁሉም መሣሪያዎች ይውጡ፣ ወዲያውኑም የ[[brand:am]] ድጋፍን ያነጋግሩ።",
                ),
                button="መግቢያና ደህንነትን ክፈት",
            ),
        },
        "auth.email_corrected": {
            "en": _Words(
                subject="Your account has a new email address",
                before=(
                    "The email address of your [[brand]] account was just corrected to this one. You sign "
                    "in with it from now on.",
                    "If it was you, there is nothing to do.",
                    "If it was not you: change your password, sign out on every device, and contact "
                    "[[brand]] support at once.",
                ),
                button="Open sign-in and security",
            ),
            "am": _Words(
                subject="መለያዎ አዲስ የኢሜይል አድራሻ አለው",
                before=(
                    "የ[[brand:am]] መለያዎ የኢሜይል አድራሻ አሁን ወደዚህ ተስተካክሏል። ከአሁን በኋላ በዚህ ይገባሉ።",
                    "ያስተካከሉት እርስዎ ከሆኑ ምንም ማድረግ አያስፈልግዎትም።",
                    "እርስዎ ካልሆኑ፦ የይለፍ ቃልዎን ይቀይሩ፣ በሁሉም መሣሪያዎች ይውጡ፣ ወዲያውኑም የ[[brand:am]] ድጋፍን ያነጋግሩ።",
                ),
                button="መግቢያና ደህንነትን ክፈት",
            ),
        },
        "auth.password_changed": {
            "en": _Words(
                subject="Your password was changed",
                before=(
                    "The password of your [[brand]] account was just changed, and every other phone and "
                    "computer was signed out.",
                    "If it was you, there is nothing to do.",
                    "If it was not you: open “Forgot password?” on the sign-in page and choose a new "
                    "password with a link sent to this address. Then contact [[brand]] support.",
                ),
                button="Open sign-in and security",
            ),
            "am": _Words(
                subject="የይለፍ ቃልዎ ተቀይሯል",
                before=(
                    "የ[[brand:am]] መለያዎ የይለፍ ቃል አሁን ተቀይሯል፤ ሌሎች ስልኮችና ኮምፒውተሮች ሁሉ ከመለያዎ ወጥተዋል።",
                    "የቀየሩት እርስዎ ከሆኑ ምንም ማድረግ አያስፈልግዎትም።",
                    (
                        "እርስዎ ካልሆኑ፦ በመግቢያ ገጹ «የይለፍ ቃልዎን ረሱ?»ን ይክፈቱ፣ ወደዚህ አድራሻ በሚላክ ሊንክ አዲስ የይለፍ ቃል ይምረጡ። ከዚያ "
                        "የ[[brand:am]] ድጋፍን ያነጋግሩ።"
                    ),
                ),
                button="መግቢያና ደህንነትን ክፈት",
            ),
        },
        "auth.recovery_code_issued": {
            "en": _Words(
                subject="A recovery code was made for your account",
                before=(
                    "Someone told [[brand]] support that they forgot the password of the [[brand]] account "
                    "with this email address, and support made a recovery code for it. The code only "
                    "starts working after a waiting period.",
                    "If it was you, there is nothing to do: wait for the time support told you.",
                    "If it was not you: sign in to your account now. Signing in stops the code. If "
                    "you cannot sign in, contact [[brand]] support at once.",
                ),
                button="Open sign-in and security",
            ),
            "am": _Words(
                subject="ለመለያዎ የማስመለሻ ኮድ ተፈጥሯል",
                before=(
                    (
                        "ይህ የኢሜይል አድራሻ ላለው የ[[brand:am]] መለያ የይለፍ ቃሉን እንደረሳ አንድ ሰው ለ[[brand:am]] ድጋፍ ነግሯል፤ ድጋፍም የማስመለሻ "
                        "ኮድ አዘጋጅቷል። ኮዱ መሥራት የሚጀምረው ከተወሰነ የመቆያ ጊዜ በኋላ ብቻ ነው።"
                    ),
                    "የጠየቁት እርስዎ ከሆኑ ምንም ማድረግ አያስፈልግዎትም፤ ድጋፍ የነገረዎትን ጊዜ ይጠብቁ።",
                    "እርስዎ ካልሆኑ፦ አሁኑኑ ወደ መለያዎ ይግቡ። መግባትዎ ኮዱን ያስቆመዋል። መግባት ካልቻሉ ወዲያውኑ የ[[brand:am]] ድጋፍን ያነጋግሩ።",
                ),
                button="መግቢያና ደህንነትን ክፈት",
            ),
        },
    }
)

# A staff member's own keys (D-151).
_NOT_ME = named(
    {
        "en": "If it was not you: sign out on every device on the page below, and tell another super "
        "administrator, or whoever runs [[brand]]'s server, at once.",
        "am": "እርስዎ ካልሆኑ፦ ከታች ባለው ገጽ በሁሉም መሣሪያዎች ይውጡ፣ ወዲያውኑም ለሌላ ዋና አስተዳዳሪ ወይም የ[[brand:am]]ን ሰርቨር "
        "ለሚያስተዳድር ሰው ይንገሩ።",
    }
)
_OPEN_SECURITY = {"en": "Open sign-in and security", "am": "መግቢያና ደህንነትን ክፈት"}
_STAFF_KEYS: dict[str, dict[str, tuple[str, ...]]] = named(
    {
        "auth.staff_password_changed": {
            "en": (
                "Your staff password was changed",
                "The password you use for [[brand]]'s staff area was just changed, and every other phone "
                "and computer was signed out.",
                "If it was you, there is nothing to do.",
            ),
            "am": (
                "የሰራተኛ የይለፍ ቃልዎ ተቀይሯል",
                "ለ[[brand:am]] የሰራተኞች ክፍል የሚጠቀሙበት የይለፍ ቃል አሁን ተቀይሯል፤ ሌሎች ስልኮችና ኮምፒውተሮች ሁሉ ከመለያዎ ወጥተዋል።",
                "የቀየሩት እርስዎ ከሆኑ ምንም ማድረግ አያስፈልግዎትም።",
            ),
        },
        "auth.staff_authenticator_changed": {
            "en": (
                "Your staff account has a new authenticator",
                "From now on the codes for [[brand]]'s staff area come from a new entry in an "
                "authenticator app. The old one no longer works, and every other phone and computer "
                "was signed out.",
                "If it was you, there is nothing to do.",
            ),
            "am": (
                "የሰራተኛ መለያዎ አዲስ የማረጋገጫ መተግበሪያ ቁልፍ አለው",
                (
                    "ከአሁን ጀምሮ የ[[brand:am]] የሰራተኞች ክፍል ኮዶች የሚመጡት በማረጋገጫ መተግበሪያ ካለ አዲስ ቁልፍ ነው። የድሮው ከእንግዲህ "
                    "አይሠራም፤ ሌሎች ስልኮችና ኮምፒውተሮች ሁሉ ከመለያዎ ወጥተዋል።"
                ),
                "የቀየሩት እርስዎ ከሆኑ ምንም ማድረግ አያስፈልግዎትም።",
            ),
        },
        "auth.staff_authenticator_link": {
            "en": (
                "A link back into your staff account was made for you",
                "Somebody made a link with which you can come back into [[brand]]'s staff area: with a new "
                "password, a new authenticator, or both. Nothing has changed yet, and this email never "
                "holds the link.",
                "If you asked for it, use the link you were given by that person.",
            ),
            "am": (
                "ወደ ሰራተኛ መለያዎ የሚመለሱበት ሊንክ ተሠርቶልዎታል",
                (
                    "ወደ [[brand:am]] የሰራተኞች ክፍል የሚመለሱበት ሊንክ ተሠርቷል፦ በአዲስ የይለፍ ቃል፣ በአዲስ የማረጋገጫ መተግበሪያ ቁልፍ፣ ወይም "
                    "በሁለቱም። እስካሁን የተቀየረ ነገር የለም፤ ይህ ኢሜይልም ሊንኩን ፈጽሞ አይይዝም።"
                ),
                "የጠየቁት እርስዎ ከሆኑ ያ ሰው የሰጠዎትን ሊንክ ይጠቀሙ።",
            ),
        },
    }
)
_NOTICE_WORDS |= {
    template: {
        code: _Words(
            subject=said[0], before=(*said[1:], _NOT_ME[code]), button=_OPEN_SECURITY[code]
        )
        for code, said in words.items()
    }
    for template, words in _STAFF_KEYS.items()
}

_NOTICE_WORDS["auth.telegram_removal_called_back"] = named(
    {
        "en": _Words(
            subject="Your Telegram account stays",
            before=(
                "Taking the Telegram account off your [[brand]] account was called back. That Telegram "
                "account can sign in again, and every phone and computer was signed out.",
                "Somebody who knew your password may have asked for it. Sign in and choose a new "
                "password now.",
                "If it was not you: contact [[brand]] support at once.",
            ),
            button="Open sign-in and security",
        ),
        "am": _Words(
            subject="የቴሌግራም መለያዎ ይቆያል",
            before=(
                (
                    "የቴሌግራም መለያውን ከ[[brand:am]] መለያዎ የማንሳቱ ጥያቄ ተሰርዟል። ያ የቴሌግራም መለያ እንደገና መግባት ይችላል፤ ሁሉም ስልኮችና "
                    "ኮምፒውተሮች ከመለያዎ ወጥተዋል።"
                ),
                "ይህን የጠየቀው የይለፍ ቃልዎን የሚያውቅ ሰው ሊሆን ይችላል። አሁን ገብተው አዲስ የይለፍ ቃል ይምረጡ።",
                "እርስዎ ካልሆኑ፦ ወዲያውኑ የ[[brand:am]] ድጋፍን ያነጋግሩ።",
            ),
            button="መግቢያና ደህንነትን ክፈት",
        ),
    }
)
_NOTICE_WORDS["auth.telegram_removed"] = named(
    {
        "en": _Words(
            subject="The Telegram account was taken off",
            before=(
                "The Telegram account, and the phone number that came with it, no longer belong to "
                "your [[brand]] account. You sign in with your email address and password.",
                "You can connect another Telegram account in your account, under “Sign-in and "
                "security”.",
                "If it was not you: change your password and contact [[brand]] support at once.",
            ),
            button="Open sign-in and security",
        ),
        "am": _Words(
            subject="የቴሌግራም መለያው ተነስቷል",
            before=(
                (
                    "የቴሌግራም መለያውና ከእሱ ጋር የመጣው ስልክ ቁጥር ከእንግዲህ ከ[[brand:am]] መለያዎ ጋር የተያያዙ አይደሉም። በኢሜይል አድራሻዎና "
                    "በይለፍ ቃልዎ ይገባሉ።"
                ),
                "በመለያዎ «መግቢያና ደህንነት» ውስጥ ሌላ የቴሌግራም መለያ ማገናኘት ይችላሉ።",
                "እርስዎ ካልሆኑ፦ የይለፍ ቃልዎን ይቀይሩ፣ ወዲያውኑም የ[[brand:am]] ድጋፍን ያነጋግሩ።",
            ),
            button="መግቢያና ደህንነትን ክፈት",
        ),
    }
)


# Deleting the own account (D-204).
_NOTICE_WORDS["auth.deletion_asked"] = named(
    {
        "en": _Words(
            subject="Your account will be deleted in 7 days",
            before=(
                "Somebody who is signed in to your [[brand]] account asked us to delete it. In 7 days "
                "your name, numbers, addresses and everything else about you will be gone, and "
                "nobody can bring them back.",
                "To keep the account: open the page below within these 7 days, signed in, and press "
                "“Keep my account”.",
                "If it was not you: keep the account, change your password, and contact [[brand]] "
                "support at once.",
            ),
            button="Keep my account",
        ),
        "am": _Words(
            subject="መለያዎ በ7 ቀናት ውስጥ ይሰረዛል",
            before=(
                (
                    "ወደ [[brand:am]] መለያዎ የገባ ሰው መለያውን እንድንሰርዝ ጠይቋል። ከ7 ቀናት በኋላ ስምዎ፣ ስልክ ቁጥሮችዎ፣ አድራሻዎችዎና "
                    "ስለ እርስዎ ያለው ሌላ ሁሉ ይጠፋል፤ ማንም ሊመልሰው አይችልም።"
                ),
                ("መለያውን ለማቆየት፦ በእነዚህ 7 ቀናት ውስጥ ገብተው ከታች ያለውን ገጽ ይክፈቱ፣ «መለያዬ ይቆይ» የሚለውንም ይጫኑ።"),
                ("እርስዎ ካልሆኑ፦ መለያውን ያቆዩ፣ የይለፍ ቃልዎን ይቀይሩ፣ ወዲያውኑም የ[[brand:am]] ድጋፍን ያነጋግሩ።"),
            ),
            button="መለያዬ ይቆይ",
        ),
    }
)
_NOTICE_WORDS["auth.deletion_called_back"] = named(
    {
        "en": _Words(
            subject="Your account stays",
            before=(
                "Your [[brand]] account will not be deleted. Everything is as it was.",
                "If it was not you: change your password and contact [[brand]] support at once.",
            ),
            button="Open sign-in and security",
        ),
        "am": _Words(
            subject="መለያዎ ይቆያል",
            before=(
                "የ[[brand:am]] መለያዎ አይሰረዝም። ሁሉም ነገር እንደነበረ ነው።",
                "እርስዎ ካልሆኑ፦ የይለፍ ቃልዎን ይቀይሩ፣ ወዲያውኑም የ[[brand:am]] ድጋፍን ያነጋግሩ።",
            ),
            button="መግቢያና ደህንነትን ክፈት",
        ),
    }
)


# Signing in with Google (D-205).
_NOTICE_WORDS["auth.google_connected"] = named(
    {
        "en": _Words(
            subject="Google was connected to your account",
            before=(
                "A Google account was just connected to your [[brand]] account. It can sign in to your "
                "account.",
                "If it was you, there is nothing to do.",
                "If it was not you: open the page below, take Google off, change your password, and "
                "sign out on every device. Then contact [[brand]] support.",
            ),
            button="Open sign-in and security",
        ),
        "am": _Words(
            subject="Google ከመለያዎ ጋር ተገናኝቷል",
            before=(
                "አንድ የGoogle መለያ አሁን ከ[[brand:am]] መለያዎ ጋር ተገናኝቷል። በእሱ ወደ መለያዎ መግባት ይቻላል።",
                "እርስዎ ከሆኑ ምንም ማድረግ አያስፈልግዎትም።",
                (
                    "እርስዎ ካልሆኑ፦ ከታች ያለውን ገጽ ይክፈቱ፣ Googleን ያንሱ፣ የይለፍ ቃልዎን ይቀይሩ፣ በሁሉም መሣሪያዎችም ይውጡ። ከዚያም "
                    "የ[[brand:am]] ድጋፍን ያነጋግሩ።"
                ),
            ),
            button="መግቢያና ደህንነትን ክፈት",
        ),
    }
)
_NOTICE_WORDS["auth.google_taken_off"] = named(
    {
        "en": _Words(
            subject="Google was taken off your account",
            before=(
                "The Google account was just taken off your [[brand]] account. It cannot sign in to "
                "your account any more.",
                "If it was you, there is nothing to do.",
                "If it was not you: change your password and contact [[brand]] support at once.",
            ),
            button="Open sign-in and security",
        ),
        "am": _Words(
            subject="Google ከመለያዎ ተነስቷል",
            before=(
                "የGoogle መለያው አሁን ከ[[brand:am]] መለያዎ ተነስቷል። ከእንግዲህ በእሱ ወደ መለያዎ መግባት አይቻልም።",
                "እርስዎ ከሆኑ ምንም ማድረግ አያስፈልግዎትም።",
                "እርስዎ ካልሆኑ፦ የይለፍ ቃልዎን ይቀይሩ፣ ወዲያውኑም የ[[brand:am]] ድጋፍን ያነጋግሩ።",
            ),
            button="መግቢያና ደህንነትን ክፈት",
        ),
    }
)


def _removal_words(language: str, days: int) -> _Words:
    if language == "am":
        return _Words(
            subject="የቴሌግራም መለያ ከመለያዎ እየተነሳ ነው",
            before=(
                (
                    f"በ{BRAND_AM} መለያዎ ገብቶ የይለፍ ቃሉን ያስገባ ሰው የቴሌግራም መለያው ለዘለቄታው እንዲነሳ ጠይቋል። ያ የቴሌግራም መለያና ከእሱ "
                    "ጋር የመጣው ስልክ ቁጥር ከአሁን ጀምሮ መግባት አይችሉም፤ ሌሎች ስልኮችና ኮምፒውተሮች ሁሉ ከመለያዎ ወጥተዋል።"
                ),
                f"እርስዎ ከሆኑ ምንም ማድረግ አያስፈልግዎትም፤ ከ{days} ቀናት በኋላ ይፈጸማል።",
                f"እርስዎ ካልሆኑ ወይም ሐሳብዎን ከቀየሩ፦ በ{days} ቀናት ውስጥ ይህን ይጫኑ። ሁሉም ነገር እንደነበረ ይሆናል።",
            ),
            button="የቴሌግራም መለያውን አቆይ",
            after=("ከዚያ አዲስ የይለፍ ቃል ይምረጡ።",),
        )
    return _Words(
        subject="A Telegram account is being taken off your account",
        before=(
            f"Somebody who is signed in to your {BRAND} account, and typed its password, asked to "
            "take the Telegram account off for good. That Telegram account, and the phone number "
            "that came with it, cannot sign in from now on, and every other phone and computer "
            "was signed out.",
            f"If it was you, there is nothing to do: it is done in {days} days.",
            f"If it was not you, or you changed your mind: press this within {days} days. "
            "Everything is as before then.",
        ),
        button="Keep the Telegram account",
        after=("Then choose a new password.",),
    )


_TEST_WORDS = named(
    {
        "en": _Words(
            subject="Test email",
            before=(
                "This is a test email from [[brand]]. If you can read it, this server can send email. "
                "There is nothing you need to do.",
            ),
        ),
        "am": _Words(
            subject="የሙከራ ኢሜይል",
            before=(
                "ይህ ከ[[brand:am]] የተላከ የሙከራ ኢሜይል ነው። ማንበብ ከቻሉ ይህ ሰርቨር ኢሜይል መላክ ይችላል ማለት ነው። "
                "ምንም ማድረግ አያስፈልግዎትም።",
            ),
        ),
    }
)


def _footer(language: str, contact: str, origin: str) -> tuple[str, str]:
    contact = " ".join(contact.split())
    line = (
        _SUPPORT[language].format(contact=contact)
        if contact
        else _HELP_PAGE[language].format(url=f"{origin}/{language}/help")
    )
    return _NEVER[language], line


def _as_text(words: _Words, link: str | None, footer: tuple[str, str]) -> str:
    parts = [*words.before]
    if link is not None:
        parts.append(f"{words.button}:\n{link}" if words.button else link)
    parts += [*words.after, "\n".join(footer)]
    return "\n\n".join(parts)


def _button(language: str, label: str, link: str) -> str:
    """A link as a button, and its address below for whoever has to copy it."""
    address = escape(link, quote=True)
    return (
        f'<p style="margin:0 0 14px"><a href="{address}" style="display:inline-block;'
        f"padding:12px 20px;border-radius:8px;background:{_GREEN};color:#ffffff;"
        f'font-weight:bold;text-decoration:none">{escape(label)}</a></p>'
        f'<p style="margin:0 0 6px;font-size:13px;color:{_SOFT}">{escape(_COPY[language])}</p>'
        f'<p style="margin:0 0 14px;font-size:13px;word-break:break-all">'
        f'<a href="{address}" style="color:{_GREEN}">{address}</a></p>'
    )


def _as_html(language: str, words: _Words, link: str | None, footer: tuple[str, str]) -> str:
    paragraph = f'<p style="margin:0 0 14px;color:{_INK}">'
    small = f'<p style="margin:0 0 6px;font-size:13px;color:{_SOFT}">'
    parts = [f"{paragraph}{escape(line)}</p>" for line in words.before]
    if link is not None and words.button is not None:
        parts.append(_button(language, words.button, link))
    parts += [f"{paragraph}{escape(line)}</p>" for line in words.after]
    parts += [f"{small}{escape(line)}</p>" for line in footer]
    return f'<div lang="{language}">{"".join(parts)}</div>'


def _compose(
    *,
    to: str,
    language: str,
    words: Mapping[str, _Words],
    links: Mapping[str, str] | None,
    contact: str,
    origin: str,
    alone: bool = False,
) -> OutgoingEmail:
    """`alone`: in this one language only."""
    first = language if language in LANGUAGES else "am"
    order = [first] if alone else [first, *(other for other in LANGUAGES if other != first)]
    link = {code: links[code] if links is not None else None for code in order}
    footers = {code: _footer(code, contact, origin) for code in order}
    texts = [_as_text(words[code], link[code], footers[code]) for code in order]
    blocks = [_as_html(code, words[code], link[code], footers[code]) for code in order]
    rule = f'<hr style="border:0;border-top:1px solid {_GREEN};margin:22px 0">'
    subject = " / ".join(words[code].subject for code in order)
    return _letter(to, first, subject, "\n\n----------\n\n".join(texts), rule.join(blocks))


def _letter(to: str, language: str, subject: str, text: str, blocks: str) -> OutgoingEmail:
    """MarkX's name above, and the page around it, for the text and for the HTML."""
    return OutgoingEmail(
        to=to,
        subject=f"{BRAND}: {subject}",
        text=f"{BRAND}\n\n{text}\n",
        html=(
            f'<!doctype html><html lang="{language}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{BRAND}</title></head><body style="margin:0;padding:20px;background:#ffffff">'
            '<div style="max-width:520px;margin:0 auto;font-family:sans-serif;font-size:16px;'
            f'line-height:1.55"><p style="margin:0 0 18px;font-size:22px;font-weight:bold;'
            f'color:{_GREEN}">{BRAND}</p>{blocks}</div></body></html>'
        ),
    )


def confirm_email(
    *,
    to: str,
    language: str,
    links: Mapping[str, str],
    hours: int,
    contact: str,
    origin: str,
    recovers: bool = True,
    corrected: bool = False,
) -> OutgoingEmail:
    """ "Is this address yours?" `links` holds each language's own link;
    `recovers`: whether a forgotten password can then be replaced by email;
    `corrected`: the address waits beside the one that signs in (D-128)."""
    words = {code: _confirm_words(code, hours, recovers, corrected) for code in LANGUAGES}
    return _compose(
        to=to, language=language, words=words, links=links, contact=contact, origin=origin
    )


def reset_email(
    *,
    to: str,
    language: str,
    links: Mapping[str, str],
    minutes: int,
    contact: str,
    origin: str,
    confirmed: bool = True,
) -> OutgoingEmail:
    """ "Forgot password?": the link that chooses a new one. `confirmed`: whether
    the address is the account owner's for certain (D-131)."""
    words = {code: _reset_words(code, minutes, confirmed) for code in LANGUAGES}
    return _compose(
        to=to, language=language, words=words, links=links, contact=contact, origin=origin
    )


def notice_email(
    *, to: str, language: str, template: str, contact: str, origin: str
) -> OutgoingEmail:
    """Something about the account's sign-in changed (`notifications.security`)."""
    page = "delete-account" if template == "auth.deletion_asked" else "account?show=security"
    links = {code: f"{origin}/{code}/{page}" for code in LANGUAGES}
    return _compose(
        to=to, language=language, words=_NOTICE_WORDS[template], links=links, contact=contact,
        origin=origin,
    )  # fmt: skip


def _price_words(
    code: str, template: str, hidden: int, soon: int, first_day: date | None, limit_days: int
) -> _Words:
    day = date_in_words(first_day, code) if first_day else ""
    if code == "am":
        because = f"{BRAND_AM} ዋጋው ለ{limit_days} ቀናት ያልተረጋገጠ ምርትን ከሽያጭ ያወርዳል።"
        press = (
            "ዋጋዎችዎና የዕቃ ብዛቶችዎ አሁንም ትክክል ከሆኑ፦ ምርቶችዎን ከፍተው «ሁሉም ዋጋዎቼና የዕቃ ብዛቶቼ አሁንም ትክክል ናቸው»ን አንድ "
            "ጊዜ ይጫኑ። ዋጋው የተቀየረ ካለ መጀመሪያ ያስተካክሉት።"
        )
        are = f"ገዢዎች አሁን {hidden} ምርቶችዎን ማዘዝ አይችሉም።"
        will = f"ከ{day} ጀምሮ ገዢዎች {soon} ምርቶችዎን ማዘዝ አይችሉም።"
        return _Words(
            subject="ምርቶችዎ ከሽያጭ ወርደዋል" if hidden else "ምርቶችዎ በቅርቡ ከሽያጭ ይወርዳሉ",
            before=tuple(
                part
                for part in (are if hidden else "", will if soon else "", because, press)
                if part
            ),
            button="ምርቶቼን ክፈት",
        )
    because = f"{BRAND} takes a product off sale when its price has not been confirmed for {limit_days} days."
    press = (
        "If your prices and stock are still right: open your products and press “All my prices and "
        "stock are still right” once. If a price has changed, correct it first."
    )
    are = f"Buyers can no longer order {hidden} of your products."
    will = f"From {day} buyers can no longer order {soon} of your products."
    if hidden and soon:
        will = f"From {day} they can no longer order {soon} more."
    return _Words(
        subject="Products of your shop are off sale"
        if hidden
        else "Your products will soon be off sale",
        before=tuple(
            part for part in (are if hidden else "", will if soon else "", because, press) if part
        ),
        button="Open my products",
    )


def prices_email(
    *, to: str, language: str, template: str, hidden: int, soon: int, first_day: date | None,
    limit_days: int, seller_id: uuid.UUID, contact: str, origin: str,
) -> OutgoingEmail:  # fmt: skip
    """A shop's prices that nobody confirmed (D-139), to an owner without Telegram."""
    words = {
        code: _price_words(code, template, hidden, soon, first_day, limit_days)
        for code in LANGUAGES
    }
    links = {code: f"{origin}/{code}/seller/{seller_id}/offers" for code in LANGUAGES}
    return _compose(
        to=to, language=language, words=words, links=links, contact=contact, origin=origin
    )


def order_email(
    *, to: str, language: str, template: str, params: Mapping[str, Any], link: str, connect: bool,
    contact: str, origin: str, telegram: bool = True,
) -> OutgoingEmail:  # fmt: skip
    """News of an order (D-166), in the language of the person's account alone: it is about
    something of theirs, in the language in which they read MarkX. `connect`: they may connect
    Telegram, and then hear of it there. `telegram`: this server has it; where it is switched off
    the email does not speak of it (D-200). Also of MarkX's bill to a shop (D-170)."""
    words = _Words(
        subject=order_email_texts.subject(template, str(params.get("order_code")), language),
        before=order_email_texts.lines(template, params, language),
        button=(
            order_email_texts.OPEN_BILL
            if template in order_email_texts.BILLS
            else order_email_texts.OPEN_HOURS
            if template in order_email_texts.ABSENCE
            else question_texts.BUTTON[template]
            if template in order_email_texts.QUESTIONS
            else shop_texts.BUTTON[template]
            if template in order_email_texts.SHOP_DAYS
            else application_texts.BUTTON
            if template in order_email_texts.APPLICATIONS
            else order_email_texts.OPEN_ORDER
        )[language],
        after=(
            " ".join(
                [order_email_texts.why(template)[language]]
                + ([order_email_texts.CONNECT[language]] if connect else [])
            ),
        )
        if telegram
        else (),
    )
    return _compose(
        to=to, language=language, words={language: words}, links={language: link},
        contact=contact, origin=origin, alone=True,
    )  # fmt: skip


def guest_email(
    *, to: str, language: str, subject: str, before: Sequence[str],
    buttons: Sequence[tuple[str, str]], after: Sequence[str], ends: Sequence[tuple[str, str]],
    contact: str, origin: str,
) -> OutgoingEmail:  # fmt: skip
    """To somebody without an account, who typed this address, or whose address somebody typed
    (D-167): one language, a button for each order, and below it the links that end these emails.
    What anybody typed is never in it."""
    footer = _footer(language, contact, origin)
    text = [
        *before,
        *(f"{label}:\n{url}" for label, url in buttons),
        *after,
        *(f"{label}:\n{url}" for label, url in ends),
        "\n".join(footer),
    ]
    paragraph = f'<p style="margin:0 0 14px;color:{_INK}">'
    small = f'<p style="margin:0 0 10px;font-size:13px;color:{_SOFT}">'
    html = "".join(
        [
            *(f"{paragraph}{escape(line)}</p>" for line in before),
            *(_button(language, label, url) for label, url in buttons),
            *(f"{paragraph}{escape(line)}</p>" for line in after),
            *(
                f'<p style="margin:0 0 4px"><a href="{escape(url, quote=True)}" '
                f'style="display:inline-block;padding:8px 0;color:{_GREEN}">{escape(label)}</a></p>'
                for label, url in ends
            ),
            *(f"{small}{escape(line)}</p>" for line in footer),
        ]
    )
    return _letter(to, language, subject, "\n\n".join(text), f'<div lang="{language}">{html}</div>')


def staff_email(
    *, to: str, language: str, params: Mapping[str, Any], contact: str, origin: str,
    template: str = staff_texts.WAITING,
) -> OutgoingEmail:  # fmt: skip
    """What waits, for a member of staff without Telegram (D-146): numbers and days. And that buyers
    were turned away (D-208)."""
    said = (
        {
            "en": (
                "Buyers were turned away today",
                "Open the staff area",
                "You sign in there as always.",
            ),
            "am": ("ዛሬ የተከለከሉ ገዢዎች አሉ", "የሰራተኞችን ክፍል ክፈት", "እንደ ወትሮው ይገባሉ።"),
        }
        if template == staff_texts.PEOPLE_REFUSED
        else {
            "en": ("What waits for you", "Open the staff area", "You sign in there as always."),
            "am": ("እርስዎን የሚጠብቁ ሥራዎች", "የሰራተኞችን ክፍል ክፈት", "እንደ ወትሮው ይገባሉ።"),
        }
    )
    words = {
        code: _Words(
            subject=said[code][0],
            before=tuple(staff_texts.lines(template, params, code)),
            button=said[code][1],
            after=(said[code][2],),
        )
        for code in LANGUAGES
    }
    links = {code: f"{origin}/{code}/admin" for code in LANGUAGES}
    return _compose(
        to=to, language=language, words=words, links=links, contact=contact, origin=origin
    )


def removal_email(
    *, to: str, language: str, links: Mapping[str, str], days: int, contact: str, origin: str
) -> OutgoingEmail:
    """A Telegram account is being taken off for good (D-135): with the link that
    calls it back."""
    words = {code: _removal_words(code, days) for code in LANGUAGES}
    return _compose(
        to=to, language=language, words=words, links=links, contact=contact, origin=origin
    )


def test_email(*, to: str, language: str, contact: str, origin: str) -> OutgoingEmail:
    """The operator's test (`python -m markx.ops.email_test`)."""
    return _compose(
        to=to, language=language, words=_TEST_WORDS, links=None, contact=contact, origin=origin
    )
