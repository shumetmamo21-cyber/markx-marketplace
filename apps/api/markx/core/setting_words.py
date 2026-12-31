"""A setting by its words, for a message (D-200)."""

from __future__ import annotations

import re

from markx.core.brand import named
from markx.core.settings_am import DESCRIPTIONS_AM
from markx.core.settings_store import SETTINGS

# Before what a setting is, its description may say that the founder has not confirmed it yet, and which
# decision it comes from. Neither belongs into a message.
_BEFORE_THE_WORDS = re.compile(
    r"^(?:PROVISIONAL|ጊዜያዊ)[^:፦]*(?:: |፦ )|^(?:The founder's|የመሥራቹ) [^:፦]{0,80}(?:: |፦ )"
)
_LONGEST_WORDS = 140

# Where the description leans on the setting before it ("the same in a day"), or names the value that
# the founder once chose: alone, in a message, that says nothing, or something that is not true any more.
_OF_THEIR_OWN: dict[str, tuple[str, str]] = {
    "auth.email_per_address_per_day": (
        "links to choose a new password asked for with one email address in a day",
        "ለአንድ ኢሜይል አድራሻ በአንድ ቀን ውስጥ አዲስ የይለፍ ቃል ለመምረጥ የሚጠየቁ ሊንኮች",
    ),
    "auth.email_requests_per_network_per_day": (
        "requests for an email from one network in a day",
        "ከአንድ ኔትወርክ በአንድ ቀን ውስጥ የሚቀርቡ የኢሜይል ጥያቄዎች",
    ),
    "auth.password_attempts_per_network_per_hour": (
        "wrong passwords from one network in an hour",
        "ከአንድ ኔትወርክ በአንድ ሰዓት ውስጥ የሚገቡ የተሳሳቱ የይለፍ ቃሎች",
    ),
    "auth.staff_lock_minutes": (
        "minutes for which a staff account is locked after too many failed sign-ins",
        "የሰራተኛ መለያ ብዙ ጊዜ ሳይሳካ ከተሞከረ በኋላ ተቆልፎ የሚቆይባቸው ደቂቃዎች",
    ),
    "auth.password_pause_minutes": (
        "minutes that somebody waits after too many wrong passwords",
        "ብዙ የተሳሳቱ የይለፍ ቃሎች ከገቡ በኋላ የሚጠበቁት ደቂቃዎች",
    ),
    "questions.per_product_a_day": (
        "how many questions one person may ask about one product in 24 hours",
        "አንድ ሰው በ24 ሰዓት ውስጥ ስለ አንድ ምርት ስንት ጥያቄ ሊጠይቅ እንደሚችል",
    ),
    "email.daily_confirmations": (
        "emails that may confirm an email address in 24 hours",
        "በ24 ሰዓት ውስጥ የኢሜይል አድራሻን ለማረጋገጥ የሚላኩ ኢሜይሎች ከፍተኛ ቁጥር",
    ),
    "email.daily_notices": (
        "emails that may tell people of a change on their account in 24 hours",
        "በ24 ሰዓት ውስጥ በመለያ ላይ የተደረገን ለውጥ ለሰዎች የሚናገሩ ኢሜይሎች ከፍተኛ ቁጥር",
    ),
    "email.daily_order_news": (
        "emails that may bring news of orders in 24 hours",
        "በ24 ሰዓት ውስጥ ስለ ትዕዛዞች አዳዲስ መረጃዎችን የሚያደርሱ ኢሜይሎች ከፍተኛ ቁጥር",
    ),
    "risk.new_account_days": (
        "days for which a new account counts as brand-new, with the limits of a new buyer",
        "አዲስ መለያ እንደ አዲስ ገዢ የሚቆጠርባቸውና የአዲስ ገዢ ገደቦች የሚሠሩበት ቀናት",
    ),
    "auth.recovery_wait_hours": (
        "hours before a recovery code made by [[brand]] staff begins to work",
        "የ[[brand:am]] ሰራተኞች የሠሩት የማስመለሻ ኮድ መሥራት እስኪጀምር ድረስ ያሉ ሰዓታት",
    ),
    "auth.sign_in_slow_seconds": (
        "seconds between two tries of one network, while many wrong passwords or codes are tried for one account",
        "ለአንድ መለያ ብዙ የተሳሳቱ የይለፍ ቃሎች ወይም ኮዶች ሲሞከሩ በአንድ ኔትወርክ ሁለት ሙከራዎች መካከል ያሉ ሰከንዶች",
    ),
    "auth.password_failures_before_pause": (
        "wrong passwords for one email address from one network address before it has to wait",
        "አንድ የኔትወርክ አድራሻ መጠበቅ ከመጀመሩ በፊት ለአንድ ኢሜይል አድራሻ የሚፈቀዱለት የተሳሳቱ የይለፍ ቃሎች",
    ),
    "auth.recovery_code_minutes": (
        "minutes for which a recovery code made by [[brand]] staff works, once it has begun to",
        "የ[[brand:am]] ሰራተኞች የሠሩት የማስመለሻ ኮድ መሥራት ከጀመረ በኋላ የሚሠራባቸው ደቂቃዎች",
    ),
    "auth.sms_daily_share_per_phone_percent": (
        "the largest share of a day's SMS, in percent, that codes to one phone number may use",
        "ወደ አንድ ስልክ ቁጥር የሚላኩ ኮዶች ከቀኑ ኤስኤምኤስ ሊጠቀሙት የሚችሉት ከፍተኛው ድርሻ፣ በመቶኛ",
    ),
    "orders.cancellations_before_cooldown": (
        "orders that a buyer may cancel before new orders are refused for a while",
        "አዲስ ትዕዛዞች ለጥቂት ጊዜ ከመቆማቸው በፊት ገዢ ሊሰርዛቸው የሚችላቸው ትዕዛዞች",
    ),
    "auth.recovery_telegram_block_days": (
        "days after a recovery with a staff code in which no Telegram account can be connected",
        "በሰራተኞች ኮድ ወደ መለያው እንደገና ከተገባ በኋላ የቴሌግራም መለያ ማገናኘት የማይቻልባቸው ቀናት",
    ),
}


def in_words(key: str, language: str) -> str:
    """What a setting is, in a few words for a message (D-200): the beginning of its description,
    up to its first full stop, and never more than fits into one line or two."""
    if key in _OF_THEIR_OWN:
        return named(_OF_THEIR_OWN[key][language == "am"])
    said = DESCRIPTIONS_AM[key] if language == "am" else SETTINGS[key].description
    said = _BEFORE_THE_WORDS.sub("", said)
    first = re.split(r"(?<=[^\d.])(?:\. |[;።፤] ?)|\.$|።$", said, maxsplit=1)[0]
    # What stands in brackets are the numbers of decisions.
    first = re.sub(
        r" ?\([^()]*(?:[A-Z]-?\d|[Bb]lueprint|ብሉፕሪንት|section|ክፍል)[^()]*\)", "", first
    ).strip()
    if len(first) > _LONGEST_WORDS:
        first = first[:_LONGEST_WORDS].rsplit(" ", 1)[0].rstrip(",፣:፦ ") + "…"
    if first.count("(") > first.count(")"):  # it was cut inside a bracket
        first = first[: first.rindex("(")].rstrip()
    return first
