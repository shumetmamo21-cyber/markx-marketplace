"""The words of what MarkX tells about an important step of somebody else (D-190).

* To a shop's owner: somebody of the team invited, confirmed, put back or took off a member, ended an
  invitation link, or left.
* To every other super administrator: the same about MarkX's staff, another role, a new fee rule, a
  setting.
* To the person themselves (`YOU`): taken off a shop's team, switched off or on again as staff, or
  given another role, also when they are no super administrator any more.

What stands in MarkX itself says who did it and whom it is about (the web app's words,
`notifications.seller_team_…` and `notifications.staff_…`). These words leave the server for
Telegram, so they say what happened and when, a role, a number, a setting's name, and the shop's
public name: never a person, never what is written in a setting (D-092). The button opens MarkX.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime
from typing import Any, Literal

from markx.core import setting_words, settings_store
from markx.core.brand import BRAND, BRAND_AM, named
from markx.core.ethiopian import moment_in_words
from markx.core.money import Money

SHOP = "seller.team_"
STAFF = "staff.team_"
FEE_RULE = "staff.fee_rule"
YOU_TAKEN_OFF = "seller.you_taken_off"
YOU_SWITCHED_OFF = "staff.you_switched_off"
YOU_SWITCHED_ON = "staff.you_switched_on"
YOU_ROLE = "staff.you_role"
YOU = frozenset({YOU_TAKEN_OFF, YOU_SWITCHED_OFF, YOU_SWITCHED_ON, YOU_ROLE})
SETTING = "staff.setting"

INVITED, LINK_ENDED, JOINED = "invited", "link_ended", "joined"
PUT_BACK, TAKEN_OFF, LEFT = "put_back", "taken_off", "left"
ROLE, WAY_BACK = "role", "way_back"

_WORDS: dict[str, dict[str, str]] = named(
    {
        SHOP + INVITED: {
            "en": "Somebody else of your shop made an invitation link to its team.",
            "am": "ከሱቅዎ ሌላ ሰው ወደ ቡድኑ የሚጋብዝ ሊንክ ሠርቷል።",
        },
        SHOP + LINK_ENDED: {
            "en": "Somebody else of your shop ended an invitation link to its team.",
            "am": "ከሱቅዎ ሌላ ሰው ወደ ቡድኑ የሚጋብዝ ሊንክ አቋርጧል።",
        },
        SHOP + JOINED: {
            "en": "Somebody else of your shop took a new member into its team.",
            "am": "ከሱቅዎ ሌላ ሰው አዲስ አባል ወደ ቡድኑ አስገብቷል።",
        },
        SHOP + PUT_BACK: {
            "en": "Somebody else of your shop put a member back into its team.",
            "am": "ከሱቅዎ ሌላ ሰው አንድን አባል ወደ ቡድኑ መልሷል።",
        },
        SHOP + TAKEN_OFF: {
            "en": "Somebody else of your shop took a member off its team.",
            "am": "ከሱቅዎ ሌላ ሰው አንድን አባል ከቡድኑ አስወግዷል።",
        },
        SHOP + LEFT: {
            "en": "A member has left the team of your shop.",
            "am": "አንድ አባል የሱቅዎን ቡድን ትቷል።",
        },
        STAFF + INVITED: {
            "en": "Another super administrator made an invitation link to [[brand]]'s staff. Role: {role}.",
            "am": "ሌላ ዋና አስተዳዳሪ ወደ [[brand:am]] ሰራተኞች የሚጋብዝ ሊንክ ሠርቷል። ሚና፦ {role}።",
        },
        STAFF + LINK_ENDED: {
            "en": "Another super administrator ended an invitation link to [[brand]]'s staff.",
            "am": "ሌላ ዋና አስተዳዳሪ ወደ [[brand:am]] ሰራተኞች የሚጋብዝ ሊንክ አቋርጧል።",
        },
        STAFF + JOINED: {
            "en": "Another super administrator took somebody into [[brand]]'s staff. Role: {role}.",
            "am": "ሌላ ዋና አስተዳዳሪ አንድን ሰው ወደ [[brand:am]] ሰራተኞች አስገብቷል። ሚና፦ {role}።",
        },
        STAFF + ROLE: {
            "en": "Another super administrator gave somebody of [[brand]]'s staff another role: {role}.",
            "am": "ሌላ ዋና አስተዳዳሪ ለአንድ የ[[brand:am]] ሰራተኛ ሌላ ሚና ሰጥቷል፦ {role}።",
        },
        STAFF + TAKEN_OFF: {
            "en": "Another super administrator switched off the account of somebody of [[brand]]'s staff.",
            "am": "ሌላ ዋና አስተዳዳሪ የአንድን የ[[brand:am]] ሰራተኛ መለያ አጥፍቷል።",
        },
        STAFF + PUT_BACK: {
            "en": "Another super administrator switched the account of somebody of [[brand]]'s staff on "
            "again. Role: {role}.",
            "am": "ሌላ ዋና አስተዳዳሪ የአንድን የ[[brand:am]] ሰራተኛ መለያ እንደገና አብርቷል። ሚና፦ {role}።",
        },
        STAFF + WAY_BACK: {
            "en": "Another super administrator made a link with which somebody of [[brand]]'s staff can "
            "come into their staff account.",
            "am": "ሌላ ዋና አስተዳዳሪ አንድ የ[[brand:am]] ሰራተኛ ወደ ሰራተኛ መለያው የሚገባበት ሊንክ ሠርቷል።",
        },
        FEE_RULE: {
            "en": "Another member of [[brand]]'s staff made a new rule for [[brand]]'s fee: {rate}, {cap}. It "
            "holds from {from}.",
            "am": "ሌላ የ[[brand:am]] ሰራተኛ ለ[[brand:am]] ክፍያ አዲስ ደንብ አውጥቷል፦ {rate}፣ {cap}። ከ{from} ጀምሮ ይሠራል።",
        },
        SETTING: {
            "en": "Another member of [[brand]]'s staff changed a setting: “{key}”.",
            "am": "ሌላ የ[[brand:am]] ሰራተኛ አንድ ቅንብር ቀይሯል፦ «{key}»።",
        },
    }
)
_WORDS |= {
    YOU_TAKEN_OFF: {
        "en": "You were taken off the team of this shop. You do not see its pages any more.",
        "am": "ከዚህ ሱቅ ቡድን ተወግደዋል። ከእንግዲህ የሱቁን ገጾች አያዩም።",
    },
    YOU_SWITCHED_OFF: {
        "en": f"Your staff account at {BRAND} was switched off. Your own account goes on.",
        "am": f"በ{BRAND_AM} ያለዎት የሰራተኛ መለያ ጠፍቷል። የራስዎ መለያ ይቀጥላል።",
    },
    YOU_SWITCHED_ON: {
        "en": f"Your staff account at {BRAND} was switched on again. Role: {{role}}.",
        "am": f"በ{BRAND_AM} ያለዎት የሰራተኛ መለያ እንደገና በርቷል። ሚና፦ {{role}}።",
    },
    YOU_ROLE: {
        "en": f"You have another role among {BRAND}'s staff: {{role}}. Sign in to the staff area again.",
        "am": f"በ{BRAND_AM} ሰራተኞች ውስጥ ሌላ ሚና አለዎት፦ {{role}}። ወደ ሰራተኞች ክፍል እንደገና ይግቡ።",
    },
}
TEMPLATES = frozenset(_WORDS)
_CAP = {
    "en": ("at most {most} for one order", "with no maximum"),
    "am": ("ለአንድ ትዕዛዝ ቢበዛ {most}", "ከፍተኛ ገደብ የለውም"),
}
_WRONG = {
    "seller.": {
        "en": "If this is a mistake, speak with the shop's owner.",
        "am": "ይህ ስህተት ከሆነ የሱቁን ባለቤት ያነጋግሩ።",
    },
    "staff.": {
        "en": "If this is a mistake, speak with another super administrator at once.",
        "am": "ይህ ስህተት ከሆነ ወዲያውኑ ሌላ ዋና አስተዳዳሪ ያነጋግሩ።",
    },
}
_WHEN = named(
    {
        "en": "When: {when}. Open [[brand]] to see who it was.",
        "am": "መቼ፦ {when}። ማን እንደሆነ ለማየት [[brand:am]]ን ይክፈቱ።",
    }
)
_ACT = {
    SHOP: {
        "en": "If you know nothing of it, take whoever it was off the team at once.",
        "am": "ስለዚህ የሚያውቁት ነገር ከሌለ ያደረገውን ሰው ወዲያውኑ ከቡድኑ ያስወግዱ።",
    },
    "staff.": {
        "en": "If you know nothing of it, switch off the staff account of whoever it was at once.",
        "am": "ስለዚህ የሚያውቁት ነገር ከሌለ ያደረገውን ሰው የሰራተኛ መለያ ወዲያውኑ ያጥፉ።",
    },
}
_SHOP_LINE = {"en": "Shop: {shop}", "am": "ሱቅ፦ {shop}"}
# As on the pages of the staff area (`labels.staffRole` of the web app; a test compares).
ROLES: dict[str, dict[str, str]] = {
    "super_admin": {"en": "Super administrator", "am": "ዋና አስተዳዳሪ"},
    "operations": {"en": "Operations", "am": "ኦፕሬሽንስ"},
    "support": {"en": "Support", "am": "ድጋፍ"},
    "catalogue": {"en": "Catalogue curator", "am": "የካታሎግ አስተባባሪ"},
    "finance": {"en": "Finance", "am": "ፋይናንስ"},
}
_KEY = re.compile(r"[a-z_]{1,40}\.[a-z_]{1,60}")
_NOT_ONE_PLAIN_LINE = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
_LONGEST_NAME = 200


class Missing(ValueError):
    """The message lacks what its words need, or has what may not leave the server."""


def _moment(params: Mapping[str, Any], key: str, lang: str) -> str:
    try:
        moment = datetime.fromisoformat(str(params[key]))
    except (KeyError, ValueError):
        raise Missing(key) from None
    if moment.tzinfo is None:
        raise Missing(key)
    return moment_in_words(moment, lang)


def percent(rate_bps: int) -> str:
    """300 basis points are "3%", 250 "2.5%"."""
    whole, rest = divmod(rate_bps, 100)
    return f"{whole}.{rest:02}".rstrip("0").rstrip(".") + "%" if rest else f"{whole}%"


def render(template: str, params: Mapping[str, Any], language: str) -> str:
    lang: Literal["en", "am"] = "en" if language == "en" else "am"
    words = _WORDS[template][lang]
    if "{role}" in words:
        role = ROLES.get(str(params.get("role")))
        if role is None:
            raise Missing("role")
        words = words.replace("{role}", role[lang])
    if "{rate}" in words:
        rate = params.get("rate_bps")
        if not isinstance(rate, int) or isinstance(rate, bool) or not 0 <= rate <= 10_000:
            raise Missing("rate_bps")
        cap = params.get("cap_santim")
        if cap is not None and (not isinstance(cap, int) or isinstance(cap, bool) or cap <= 0):
            raise Missing("cap_santim")
        capped, uncapped = _CAP[lang]
        most = capped.replace("{most}", Money(cap).format(lang)) if cap else uncapped
        words = words.replace("{rate}", percent(rate)).replace("{cap}", most)
        words = words.replace("{from}", _moment(params, "valid_from", lang))
    if "{key}" in words:
        key = params.get("key")
        if not isinstance(key, str) or not _KEY.fullmatch(key):
            raise Missing("key")
        # In its own words (D-200); a setting that is gone by now has only its name.
        there = key in settings_store.SETTINGS
        words = words.replace("{key}", setting_words.in_words(key, lang) if there else key)
    a_shop = template.startswith("seller.")
    when = _WHEN[lang].replace("{when}", _moment(params, "at", lang))
    if template in YOU:
        when += " " + _WRONG["seller." if a_shop else "staff."][lang]
    elif template != SHOP + LEFT:
        when += " " + _ACT[SHOP if a_shop else "staff."][lang]
    lines = [
        {"en": f"{BRAND}: ", "am": f"{BRAND_AM}፦ "}[lang] + words,
        when,
    ]
    if a_shop:
        shop = params.get("shop_name")
        if not isinstance(shop, str) or not shop.strip() or _NOT_ONE_PLAIN_LINE.search(shop):
            raise Missing("shop_name")
        # Last, so nothing in a name is read as a placeholder.
        lines.insert(0, _SHOP_LINE[lang].replace("{shop}", shop[:_LONGEST_NAME]))
    return "\n".join(lines)
