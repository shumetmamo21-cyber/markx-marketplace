"""The price in a shop's own post (D-210), read as people write it here, or a question to the shop.

A price is taken only when a number is *said* to be one: birr stands beside it, or "price" before it. And
only when it can mean one thing. Two prices, an old and a new one, a price for each size, for two pieces,
for a kilo or a month, "from 2,500" and "12,50": of each of these MarkX asks, and never picks one.
Everything that looks like a number and is none (a telephone number, 128GB, size 42, 12 months) is taken
out first.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

from markx.core.money import SANTIM_PER_BIRR

MOST_BIRR = 100_000_000
# Less than that is hardly the price of goods: zeros are missing ("35 birr" for a tent).
LEAST_BIRR = 50


class Why(StrEnum):
    """Why no price was taken."""

    NONE = "none"  # the post names none
    SEVERAL = "several"  # two or more that differ
    UNCLEAR = "unclear"  # one that can mean two things, or is not for one piece


@dataclass(frozen=True, slots=True)
class Price:
    santim: int | None
    why: Why | None
    # Every price that stands there: where MarkX asks, the shop presses the right one.
    seen: tuple[int, ...] = ()


_BIRR = r"(?:birrs?|birre?|bir|brr|br\.?|etb|ብር|ቢር)"
# A letter beside it would make another word of it: "brown", "ብርድ", "ብርቱካን".
_BEFORE = rf"(?<![^\W\d_])(?:{_BIRR})(?![^\W\d_])"
_AFTER = rf"{_BIRR}(?![^\W\d_]|\.\w)"
_LABEL = (
    r"(?:(?<![^\W\d_])(?:price|prices|prise|pric|cost|costs|waga|wagaw|wga|dega)(?![^\W\d_])"
    r"|(?<!\w)(?:በ|የ|ከ)?(?:ቅናሽ\s+)?ዋጋ(?:ው|ዉ|ዋ|ችን|ቸው)?(?!\w)|💰|💵|💲|🏷)"
)
# 12,500 · 12 500 · 12500 · 12.5 · 1,200.50
_NUMBER = r"\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d{1,3}(?:[ \u00a0]\d{3})+(?!\d)|\d+(?:[.,]\d+)*"
_THOUSAND = r"(?:k|ሺህ?|ሽህ?|thousand|shi|shih)"
_MILLION = r"(?:m|million|ሚሊዮን|ሚልዮን|ሚሊየን)"
_TIMES = rf"(?:\s?(?P<times>{_THOUSAND}|{_MILLION})(?![^\W\d_]))?"
_SIGN = r"(?:\s*/\s*[=\-]|\s*/=)?"
_FIND = re.compile(
    rf"(?P<before>{_BEFORE}[ \t]*[:.\-=፦፡]*[ \t]*)?(?<![\d.,])(?P<number>{_NUMBER}){_TIMES}{_SIGN}"
    rf"(?:[ \t]*[\-–]?[ \t]*\(?(?P<after>{_AFTER}))?",
    re.IGNORECASE,
)
# What a number counts, when it is no price.
_COUNTS = re.compile(
    r"\s*[\-–]?\s*(?:"
    r"(?:gb|tb|mb|kb|g|gm|gms|gram|grams|kg|kgs|kilo|kilos|mg|ml|cl|l|lt|ltr|litre|litres|liter|liters|cm|mm|m|km|meter"
    r"|meters|metre|metres|inch|inches|in|ft|feet|w|watt|watts|kw|v|volt|volts|a|ah|mah|hz|khz|mhz|ghz|mp|megapixel"
    r"|megapixels|hp|cc|rpm|psi|bar|x|pcs|pc|pieces|piece|pairs|pair|sets|set|pages|page|year|years|yrs|yr|month"
    r"|months|week|weeks|day|days|hour|hours|hrs|hr|min|mins|minutes|am|pm|th|nd|rd|st|floor|core|cores|gen|seater"
    r"|seats|seat|person|people|bit|d|g\b|in1|in 1|way|ways|speed|door|doors|drawer|drawers|burner|burners|star|stars)(?![^\W\d_])"
    r"|%|\"|''|”|″|°"
    r"|(?:ጂቢ|ጊባ|ጅቢ|ቴራ|ኪሎ|ኪ\.?ግ|ግራም|ሊትር|ሊ\b|ሚሊ|ሜትር|ሴ\.?ሜ|ሳ\.?ሜ|ኢንች|ዋት|ቮልት|ፍሬ|ጥንድ|ጥንዶች|ሰው|ሰዎች|ሰዓት|ሰአት|ደቂቃ"
    r"|ዓመት|አመት|ዓመታት|አመታት|ወር|ወራት|ቀን|ቀናት|ሳምንት|ገጽ|ገፅ|ኛ|ፎቅ|በመቶ|ፐርሰንት|ቁጥር|ዓይነት|አይነት|ካሬ|በር|መሳቢያ|እግር)\w*)",
    re.IGNORECASE,
)
# What stands right before a number that is no price.
_NAMED = re.compile(
    r"(?:\b(?:size|sizes|sz|no|number|model|year|ram|rom|storage|room|shop|office|floor|code|item|art|version|page|class|grade"
    r"|series|gen|dvd|usb|core i|i|note|spark|hot|camon|pop|redmi|galaxy|a|s|x|m|f|y|c|v|p|z|iphone|pro|mi|hp|dell|t|r|ps)[\s:#.\-]*"
    r"|(?:መጠን|ቁጥር|ሳይዝ|ሞዴል|ሱቅ|ቢሮ|ፎቅ|ክፍል|ቤት|ኮድ|አይፎን|ዓ\.?ም|ዘመን|ስልክ)\s*[:፦፡#.\-]?\s*|#\s?)$",
    re.IGNORECASE,
)
# Money that is not the price of the goods: on its way to the buyer, a part of it, or a rule.
_OTHER_MONEY = re.compile(
    r"deliver|shipping|transport|ማድረሻ|ማድረስ|መላኪያ|ዴሊቨሪ|ደሊቨሪ|ዲሊቨሪ|ትራንስፖርት|ማጓጓዣ"
    r"|extra|additional|ተጨማሪ|ለብቻ|ማተም|ለማተም|ማስገጠሚያ|month(?:ly)?\b|በ?የ?ወሩ|በወር|ወርሃዊ|installment|በክፍያ"
    r"|deposit|advance|down\s?payment|pre\s?pay|ቅድሚያ|ቅድመ|ቀብድ|መያዣ|fee\b|install|ገጠማ|መግጠሚያ",
    re.IGNORECASE,
)
_INCLUDED = re.compile(r"ጨምሮ|ጋር|includ", re.IGNORECASE)
# It is a price, and not that of one piece, or not a certain one.
_NOT_OF_ONE = re.compile(
    r"\b(?:start\w*|from|up\s?to|upto|per|each\s+kilo|a\s+(?:kilo|kg|metre|meter|month|day|dozen|pair|box|carton)"
    r"|dozen|doz|wholesale|whole\s+sale|daily|rent|weekly|bulk|minimum|min\s+order|was|before|old|now|instead|off|discount\w*"
    r"|save|reduced|previous\w*|regular|only\s+for\s+\d|for\s+\d+\s*(?:pcs|pieces|pairs)?|\d+\s*(?:pcs|pieces|pairs|piece|for))\b"
    r"|/\s*(?:kg|kilo|m|metre|meter|pc|pcs|piece|dozen|doz|month|day|pair|box|l|litre|liter)\b"
    r"|\bj[ae]m[ie]?ro\b|\bk[ie]ray\b|\bbe\s?(?:ken|wer|kilo|meter|derzen)\b|ጀምሮ|ጀምረ|ጀምሮ|እስከ|በኪሎ|ኪሎ\b|በሜትር|ሜትሩ|በደርዘን|ደርዘን|ጅምላ|በጅምላ|በቀን|ኪራይ|ለኪራይ|ለእያንዳንዱ|ነበር|የነበረ|የነበረው|በፊት"
    r"|ቀድሞ|ድሮ|ቅናሽ\s+ያለው|ከ?\s?\d+\s?%|ፐርሰንት|በመቶ|ሁለቱ|ሦስቱ|ሶስቱ|ለሁለት|ለሶስት|ለሦስት|\dቱ|\d\s?ፍሬ|\d\s?ጥንድ|ሁሉም\s+በ",
    re.IGNORECASE,
)
# Words that stand with a number because nobody says the price there.
_ASK_US = re.compile(
    r"(?:price|ዋጋ\w*|waga)\s*[:\-=፦፡]*\s*(?:በ?(?:ውስጥ|ኢንቦክስ|ስልክ)|inbox|dm|call|ask|contact|on\s+call|negotiable|ይደውሉ|ይጠይቁ)",
    re.IGNORECASE,
)
_DIGIT_LIKE = re.compile(r"(?<=\d)[oO](?=[\doO]|\b)|\b[oO](?=\d{2})")
_BETWEEN = re.compile(r"^\s*(?:[\-–—~/]|to|or|እስከ|ወይም|ወደ)\s*$", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class _Found:
    said: str
    value: int | None  # santim; None: it can mean two things
    at: int
    end: int
    line: int


def _value(number: str, times: str | None) -> int | None:
    """Santim, or None when nobody can know what it means."""
    plain = number.replace("\u00a0", " ")
    # "12.500 birr": nobody writes a birr with three places behind the point.
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", plain):
        plain = plain.replace(".", ",")
    if times:
        factor = 1_000_000 if re.fullmatch(_MILLION, times, re.IGNORECASE) else 1_000
        # "12.5k": here a point is a point. "12,5k" and "1,250k" nobody writes with one meaning.
        if not re.fullmatch(r"\d{1,3}(?:\.\d{1,2})?", plain):
            return None
        whole, _, rest = plain.partition(".")
        santim = (int(whole) * 100 + int(rest.ljust(2, "0") or 0)) * factor * SANTIM_PER_BIRR // 100
        return santim
    if re.fullmatch(
        r"\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d{1,3}(?: \d{3})+|\d+|\d{4,}\.\d{1,2}|\d{1,3}\.\d{2}",
        plain,
    ):
        whole, _, rest = plain.partition(".")
        digits = re.sub(r"[^\d]", "", whole)
        # "12.50 birr": twelve birr and a half is no price of goods, and 12,500 without its end is.
        if rest and len(digits) < 3:
            return None
        return int(digits) * SANTIM_PER_BIRR + int(rest.ljust(2, "0") or 0)
    return None


def _line_at(text: str, at: int) -> tuple[int, str]:
    start = text.rfind("\n", 0, at) + 1
    end = text.find("\n", at)
    return text.count("\n", 0, at), text[start : end if end >= 0 else len(text)]


def _clause(text: str, at: int, end: int) -> str:
    """The words around a number that speak of it: to the next sign that parts two things, or line."""
    before = re.split(r"[\n|•✅✔☑➡,;።፣፤]|\s{3,}|[.!?](?=\s)", text[:at])[-1]
    after = re.split(r"[\n|•✅✔☑➡,;።፣፤]|\s{3,}|[.!?](?=\s|$)", text[end:])[0]
    return f"{before}\0{after}"


# "From 45,000 to 42,000 birr", "was 3,500, now 2,500": birr stands at one of them alone.
_FROM_TO = re.compile(
    rf"(?<![\d.,])({_NUMBER})\W{{0,6}}(?:ብር|birr|br|etb)?\W{{0,6}}(?:ወደ|to|now|አሁን|➡|→)\W{{0,6}}({_NUMBER})(?!\s*(?:gb|cm|inch|ኢንች))",
    re.IGNORECASE,
)


def _alone(text: str) -> tuple[int, ...]:
    """A number that stands on a line by itself: nobody says that it is the price, so the shop is asked
    whether it is."""
    rows = re.findall(r"^[^\w\n]*(\d{3,7}|\d{1,3}(?:,\d{3})+)[^\w\n]*$", text, re.MULTILINE)
    values = (int(one.replace(",", "")) * SANTIM_PER_BIRR for one in rows)
    return tuple(dict.fromkeys(one for one in values if LEAST_BIRR * 100 <= one <= MOST_BIRR * 100))


def read_price(text: str) -> Price:
    """The one price of a post, in santim. The caller has taken out telephone numbers and links."""
    text = text.replace("\u066b", ".").replace("\u066c", ",")
    if re.search(
        r"\d[\d.,]*[oO][\doO.,]*\s*(?:" + _BIRR + ")|(?:" + _BIRR + r")\s*\d*[oO]\d",
        text,
        re.IGNORECASE,
    ):
        return Price(None, Why.UNCLEAR)  # "1O00": a letter among the digits
    found: list[_Found] = []
    unclear = False
    for match in _FIND.finditer(text):
        number, times = match["number"], match["times"]
        at, end = match.start("number"), match.end()
        label = _labelled(text, match.start())
        money = bool(match["before"] or match["after"])
        if times and not (money or label) and not re.fullmatch(_THOUSAND, times, re.IGNORECASE):
            continue  # "5m": five metres
        alone = (
            re.match(
                r"\W*(?:\n|$|(?:only|last|fixed|final|bicha|ብቻ|የመጨረሻ|ቋሚ)(?!\w))",
                text[end:],
                re.IGNORECASE,
            )
            is not None
        )
        if not (money or label or (times and re.fullmatch(r"[kK]|ሺህ?|ሽህ?", times) and alone)):
            continue  # "18k gold"
        if re.search(r"\+\s*$", text[: match.start()]) or number == "925":
            continue  # "+300 birr" for a name on it; and ብር is silver, too
        counts = _COUNTS.match(text, match.end("number"))
        if not money and (counts or (_NAMED.search(text[:at]) and not label)):
            continue
        clause = _clause(text, match.start(), end)
        if _OTHER_MONEY.search(clause) and not _INCLUDED.search(clause):
            continue
        if not money and not label and _NAMED.search(text[:at]):
            continue
        value = _value(number, times)
        if _spaced_after_a_size(text, number, at, label):
            value = None
        if value is not None and not LEAST_BIRR * 100 <= value <= MOST_BIRR * 100:
            value = None
        if _NOT_OF_ONE.search(clause):
            unclear = True
        line, _ = _line_at(text, at)
        found.append(_Found(text[match.start() : end].strip(), value, match.start(), end, line))
    if not found:
        return Price(None, Why.NONE, _alone(text))
    both = _FROM_TO.search(text)
    values = [_value(one, None) for one in both.groups()] if both else []
    seen = tuple(
        dict.fromkeys(one for one in (*values, *(each.value for each in found)) if one is not None)
    )
    if len(seen) > 1 or _has_a_range(text, found):
        return Price(None, Why.SEVERAL, seen)
    if unclear or len(seen) != 1 or any(one.value is None for one in found):
        return Price(None, Why.UNCLEAR, seen)
    return Price(seen[0], None, seen)


def _labelled(text: str, at: int) -> bool:
    """ "Price:" stands before it, with nothing between them that is another thing."""
    start = text.rfind("\n", 0, at) + 1
    before = text[start:at]
    labels = list(re.finditer(_LABEL, before, re.IGNORECASE))
    if labels:
        return (
            re.fullmatch(
                r"[\s:.\-=፦፡>→➡🔥💥✅👉*_~]*(?:is|ነው|only|ብቻ|=)?[\s:.\-=፦፡>→➡👉*_~]*",
                before[labels[-1].end() :],
            )
            is not None
        )
    # The label may stand alone on the line above.
    above = (
        text[:start].rstrip().rsplit("\n", 1)[-1].strip(" :-=፦፡*_💰💵👇⬇️")
        if not before.strip(" 👉➡*_-💰💵")
        else ""
    )
    return re.fullmatch(_LABEL, above, re.IGNORECASE) is not None


def _spaced_after_a_size(text: str, number: str, at: int, label: bool) -> bool:
    """ "ቁጥር 42 500 ብር" is size 42 and 500 birr. So a number with a space in it is one number only right
    behind "price"; anywhere else nobody knows."""
    return bool(re.search(r"[ \u00a0]", number)) and not label


def _has_a_range(text: str, found: list[_Found]) -> bool:
    """ "12,000 - 15,000 birr", "500/600 ብር": a number right before the price, joined to it."""
    for one in found:
        before = re.search(
            r"(\d[\d.,]*)\s*(?:k|ሺህ?)?\s*(?:birr|br|etb|ብር)?\s*(?:[\-–—~/]|to|or|እስከ|ወይም|ወደ)\s*$",
            text[: one.at],
            re.IGNORECASE,
        )
        if before and not re.search(
            r"\d\s*(?:gb|tb)?\s*/\s*$", text[: one.at] if "/" not in before[0] else ""
        ):
            return True
        if before:
            return True
    return False
