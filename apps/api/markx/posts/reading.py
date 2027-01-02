"""What a shop's own post says (D-210, blueprint S-18): its goods as MarkX would put them up.

Shops here have sold in Telegram channels for years: some photos, a few words, a price. This module reads
such a text, in Amharic, in English or mixed, by rules and by the word list of the search
(`search/words.tsv`, D-169). It uses no paid service, and it asks nobody else.

**It never guesses.** What it is sure of it takes; of everything else it says what is missing, and the shop
answers before anything goes on sale (`Ask`). Telephone numbers, names in messengers, links, and lines
such as "call us" stay out of the description, because a buyer gets the shop's number with the order. The
shop sees what was left out.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from itertools import pairwise

from markx.catalog import units
from markx.catalog.choices import COLOURS, LETTERS, colour_kept
from markx.core import public_words
from markx.core.ethiopic import is_ethiopic_char
from markx.posts.prices import Why, read_price
from markx.posts.units_read import read_price_and_unit, without_the_unit
from markx.search.words import GOODS, Unit, Words, split

TITLE_MAX = 100
TEXT_MAX = 4_096  # what Telegram allows, and the field on the page
# A title stands at the beginning of its line, and so does what a line sells: nothing looks further.
LINE_LOOKED_AT = 300


class Ask(StrEnum):
    """What the shop has to say before the product can be put up."""

    PRICE = "price"
    PRICES = "prices"  # two or more stand there
    PRICE_UNCLEAR = "price_unclear"
    SEVERAL = "several"  # several products in one post
    COLOURS = "colours"  # two colours: whether it comes in both, or has both
    TITLE = "title"
    CATEGORY = "category"
    SOLD = "sold"  # it says that it is sold
    NO_GOODS = "no_goods"  # a greeting, or "we have moved"


@dataclass(frozen=True, slots=True)
class Read:
    title: str = ""
    description: str = ""
    price_santim: int | None = None
    # What the price is for: a piece, a kilo and so on (D-215).
    unit: str = "piece"
    # Where MarkX asks: the prices and the categories that came into question.
    prices: tuple[int, ...] = ()
    category: str | None = None
    categories: tuple[str, ...] = ()
    condition: str | None = None  # "new", "used", or nothing is said
    sizes: tuple[str, ...] = ()
    # Every colour that is named, and those that it can be had in: a list of them, not "red with white".
    colours: tuple[str, ...] = ()
    comes_in: tuple[str, ...] = ()
    left_out: tuple[str, ...] = ()
    asks: tuple[Ask, ...] = ()


# -- letters and signs ------------------------------------------------------------------------------

# Pictures, arrows, ticks and lines: in a channel they are decoration.
_DECOR = re.compile(
    "[\U0001f000-\U0001faff\U0001f1e6-\U0001f1ff\u2190-\u21ff\u2300-\u27bf\u2900-\u297f\u2b00-\u2bff"
    "\u3030\u303d\ufe0f\u200d\u20e3\u2500-\u259f\u25a0-\u25ff\u2022\u00b7\u2023\u2043\u204c\u204d]"
)
_RULE = re.compile(r"^[\s\-_=*~.•·—–➖━─═#+|/\\]*$")
_HASHTAG = re.compile(r"#\s?([^\W\d_][\w]*)")
_KEYCAP = re.compile("([0-9])\ufe0f?\u20e3")


def _bare(line: str) -> str:
    """A line without its decoration."""
    line = _KEYCAP.sub(r"\1", line)
    line = _DECOR.sub(" ", line)
    # Telegram's signs for thick and slanted letters; "120*190" is a measure.
    line = re.sub(r"(?<!\d)[*_~`]{1,3}|[*_~`]{1,3}(?!\d)|~{2}|`", "", line)
    return " ".join(line.split()).strip(" -–—=:|>,.፣፡")


# -- what stays out ---------------------------------------------------------------------------------

_PHONE = re.compile(
    r"(?<![\d.,])(?:\+?\s?251|00251|0)?[\s\-./()]{0,2}(?:[79]\d)(?:[\s\-./]{0,2}\d){7}(?![\d])"
    r"|(?<![\d.,])0[\s\-./]?11(?:[\s\-./]{0,2}\d){7}(?!\d)|(?<!\d)\+\d(?:[\s\-./()]{0,2}\d){7,13}"
)
_LINK = re.compile(
    r"(?:https?://|www\.)\S+|\b(?:t|telegram|wa|m|fb|instagram|facebook|tiktok)\s?\.\s?(?:me|com)\s?/\s?\S+"
    r"|[\w.+-]+@[\w-]+\.\w{2,}|(?<![\w@])@\s?[A-Za-z]\w{2,}|\b[a-z0-9-]{2,}\.(?:com|net|org|et|shop|store)\b(?:/\S*)?",
    re.IGNORECASE,
)
# Somebody by name, and a name in a messenger without its sign. "Miss Dior" is a perfume, "Mr Price" a maker
# of clothes, and "refrigerator" has an "ig" in it: so only what can be nothing else.
_SOMEBODY = re.compile(
    r"(?<!\w)(?:ወ/ሮ|ወ/ሪት|ወ/ት|አቶ|ባለቤት(?!\s+(?:ይሁ|ነ|ለመ|መሆ)))\s+[\u1200-\u137f]{2,}|(?<!\w)(?:Mr|Mrs|Ms)\.\s?[A-Z][a-z]+|\b[Oo]wner\s?:\s?[A-Z][a-z]+"
    r"|(?<!\w)(?i:telegram|tg|ig|insta(?:gram)?|tik\s?tok|facebook|fb|ቴሌግራም|ኢንስታግራም|ቲክቶክ)"
    r"(?:\s*[:፦፡@]\s*[A-Za-z][\w.]{3,}|\s+(?=[a-z\d.]*[_\d.])[a-z][a-z\d_.]{4,})\s*$"
    r"|(?<!\w)(?i:ዜሮ|zero)\s+(?i:ዘጠኝ|ሰባት|nine|seven)"
)
_MESSENGER = (
    r"(?:telegram|whats\s?app|imo|viber|messenger|instagram|insta|facebook|fb|tik\s?tok|you\s?tube"
    r"|ቴሌ\s?ግራም\w*|ዋ[ትት]ስ\s?አ[ፕፑ]\w*|ፌስ\s?ቡክ\w*|ኢንስታ\w*|ቲክ\s?ቶክ\w*|ዩቲዩብ\w*|ኢሞ|ቫይበር)"
)
# A line that is about how to reach the shop, where it stands or when it is open, and not about the goods.
_ABOUT_THE_SHOP = re.compile(
    r"\b(?:call(?:\s+(?:us|now|me|or|for))?|calls?\s*:|contact(?:\s+us)?|phone\s*(?:no|number|:)|tel\b|mobile\s*:|dm\b|inbox|in\s?box|text\s+us|message\s+us"
    r"|order\s+(?:now|via|on|by|through|here)|to\s+order|for\s+(?:more\s+)?(?:info\w*|order|details)|more\s+info\w*|join|subscribe|follow\s+us|our\s+(?:channel|shop|store|address|location|page|group)"
    r"|visit\s+(?:us|our)|address|adress|location|located|find\s+us|open\s+(?:from|daily|every|mon)|working\s+hours?|opening\s+hours?"
    r"|share\s+(?:it|this|our)|forward\s+this|come\s+and|first\s+come)\b"
    r"|ይደውሉ|ደውሉ|ይደዉሉ|ደዉሉ|ይደውሉልን|ደውሉልን|ስልክ\s*(?:ቁጥር|[:፦፡])|ስልክ\s*$|ስ\.?ቁ|ያግኙን|ያናግሩን|ያነጋግሩን|ይጻፉልን|ይፃፉልን|ጻፉልን|ፃፉልን|በውስጥ|ኢንቦክስ"
    r"|ለማዘዝ|ለበለጠ|ለተጨማሪ|መረጃ|አድራሻ\w*|አድራሻችን|ቦታ\s*[:፦፡]|የምንገኝበት|ይምጡ|ይጎብኙን|ጎብኙን|እንገኛለን|ቻናል\w*|ይቀላቀሉ|ተቀላቀሉ|ይከታተሉ"
    r"|ሼር|ያጋሩ|ክፍት\s*(?:ነን|ነው|ሰዓት)|የሥራ\s*ሰዓት|የስራ\s*ሰ[ዓአ]ት|join\b",
    re.IGNORECASE,
)
# Where shops stand: a line of such words and nothing else of the goods.
_PLACE = re.compile(
    r"\b(?:bole|merkato|mercato|piassa|piazza|megenagna|mexico|sarbet|4\s?kilo|6\s?kilo|cmc|gerji|ayat|kazanchis|lebu|jemo|saris|gotera"
    r"|medhanialem|edna\s?mall|(?:\d+(?:st|nd|rd|th)|ground|first|second|third)\s+floor|shop\s*(?:no|number|#)|mall|plaza|building|bldg|center|centre|branch)\b"
    r"|ቦሌ|መርካቶ|ፒያሳ|ፒያ[ሳሣ]|መገናኛ|ሜክሲኮ|ሳር\s?ቤት|ካዛንቺስ|ጀሞ|ሳሪስ|ለቡ|ገርጂ|አያት|ሲኤምሲ|ጎተራ|ቃሊቲ|ሕንፃ|ህንፃ|ህንጻ|ሕንጻ|ፕላዛ|ሞል|(?:ኛ|\d)\s*ፎቅ|የሱቅ\s*ቁጥር|ሱቅ\s*ቁ|ቅርንጫፍ|ፊት\s?ለፊት|አጠገብ|ጎን",
    re.IGNORECASE,
)
# Said in every second post, and of no one's goods.
_SLOGAN = re.compile(
    r"^(?:(?:big|special|hot|best|super|mega|flash|limited)\s+(?:sale|offer|deal|price|discount|time\s+offer)s?|new\s+(?:arrival|stock|collection|in)s?(?:\s+\w+)?"
    r"|(?:now\s+)?(?:available|in\s+stock|restocked|back\s+in\s+stock)(?:\s+(?:now|again|in\s+stock))?|for\s+sale|hurry(?:\s+up)?|don'?t\s+miss.*|good\s+(?:news|morning|evening).*|hello.*|selam.*"
    r"|free\s+delivery.*|we\s+(?:have\s+)?deliver.*|delivery\s+(?:is\s+)?(?:available|free|service|all|in|to|within).*|cash\s+on\s+delivery.*|limited\s+(?:stock|edition|quantity).*|order\s+now.*|only\s+\d+\s+(?:left|pcs).*"
    r"|negotiable|slightly\s+negotiable|fixed(?:\s+price)?|price\s+is\s+fixed|best\s+(?:quality|price).*|thank\s+you.*|sale"
    r"|አዲስ\s+(?:የ?ገባ|የገቡ|ገቢ|ነገር).*|አሁን\s+(?:ገብቷል|አለን|ይገኛል).*|ገብቷል.*|ገብተዋል.*|በድጋሚ\s+ገብ\w*.*|ለሽያጭ(?:\s+የቀረበ)?|የሚሸጥ|ታላቅ\s+ቅናሽ.*|ልዩ\s+ቅናሽ.*|ቅናሽ|ነ[ፃጻ]\s*(?:ማድረሻ|ዴሊቨሪ|ደሊቨሪ|ዲሊቨሪ).*|(?:ዴ|ደ|ዲ)ሊቨሪ\s*(?:አለን|አለ|እናደርሳለን|ነ[ፃጻ]).*|ያሉበት\s+.*እናደርሳለን.*|ባሉበት\s+.*እናደርሳለን.*|.*በነ[ፃጻ]\s+እናደርሳለን.*"
    r"|ሰላም.*|እንኳን\s+.*|እናመሰግናለን.*|ፍጠኑ.*|ይፍጠኑ.*|ሳያልቅ.*|ሳያልቅባችሁ.*|ብዛት\s+የለውም.*|ውስን\s+ብዛት.*|ጥራት\s+ያለው|ዋስትና\s+ያለው|ድርድር\s+አለው|መደራደር\s+ይቻላል|ቋሚ\s+ዋጋ|ፊክስ)$",
    re.IGNORECASE,
)
_SOLD = re.compile(
    r"(?<!\w)(?:sold(?:\s*out)?|out\s+of\s+stock)(?!\w)|ተሸጧል|ተሸጠ|ተሽጧል|ተሽጠዋል|ተሸጠዋል|አልቋል|አልቀዋል",
    re.IGNORECASE,
)
_GREETING = re.compile(
    r"\b(?:happy|merry|congratulations|eid\s+mubarak|melkam|we\s+have\s+moved|new\s+address|we\s+are\s+closed|will\s+be\s+closed)\b"
    r"|መልካም|እንኳን\s+(?:አደረ|ለ|በ)|አድራሻ\s+(?:ቀይ|ለው)|ተዛው|ተዘዋው|ዝግ\s+(?:ነን|ነው|እንሆ)|ውድ\s+ደንበኞ",
    re.IGNORECASE,
)

# -- new or used ------------------------------------------------------------------------------------

_USED = re.compile(
    r"\b(?:used|second[\s-]?hand|2nd[\s-]?hand|pre[\s-]?owned|refurbished|renewed|lightly\s+used|fairly\s+used)\b"
    r"|ያገለገለ\w*|ያገለገሉ|ጥቅም\s+ላይ\s+የዋለ|ሁለተኛ\s+እጅ|ሰከንድ\s?ሀንድ|ሰከንድ\s?ሃንድ|ዩዝድ|ዩስድ|\byagel[ae]g[ae]?l[ae]\w*|\byageligel\w*|\bagelg[ie]l\w*|የተነዳ|ያገለገለች",
    re.IGNORECASE,
)
_NOT_USED = re.compile(
    r"\b(?:not|never|un)\s?-?used\b|ያልተጠቀሙ\w*|ያላገለገለ|ጥቅም\s+ላይ\s+ያልዋለ", re.IGNORECASE
)
_NEW = re.compile(
    r"\b(?:brand\s*new|new|sealed|unopened|unused|100%\s*new)\b(?!\s+(?:arrival|stock|collection|year|address|location|branch|shop|in\s*(?:!|stock|town|store)|balance|ye))"
    r"|(?<!\w)አዲስ(?!\s*(?:አበባ|ዓመት|አመት|የ?ገባ|የገቡ|ገቢ|ዘመን|ዕቃ|እቃ|ቅርንጫፍ|ሱቅ|አድራሻ))|ያልተከፈተ|ያልተጠቀሙ\w*|ያልተለበሰ|እሽግ|\bnever\s+(?:opened|worn)\b|\baddis\b(?!\s*(?:ab[ae]ba|flash))",
    re.IGNORECASE,
)


# "Like new" is said of what is not new, and so is how old it is.
_AS_NEW = re.compile(
    r"\b(?:like|almost|nearly|as\s+good\s+as|looks?(?:\s+like)?|close\s+to|same\s+as|practically)\s+(?:brand\s*)?new\b"
    r"|(?:ልክ\s+)?እንደ\s*አዲስ\w*|አዲስ\s+(?:የ?ሚመስል|ይመስላል)|(?<!for )\b(?:\d+|a|one|two|three|few)\s+(?:months?|years?|weeks?|yrs?)\s+old\b(?!\s+(?:bab|kid|child|boy|girl))|\bopen[\s-]?box\b"
    r"|(?:\d+|አንድ|ሁለት|ሦስት|ሶስት)\s*(?:ወር|ዓመት|አመት)\s+(?:የሰራ|የሠራ|የተጠቀምኩ\w*|የቆየ)",
    re.IGNORECASE,
)
# New is only a part of it: the goods themselves may be old.
_A_NEW_PART = re.compile(
    r"\bnew\s+(?:battery|cover|covers|tyres?|tires?|screen|display|paint|engine|motor|charger|case|strap|belt|sole|seat|seats|lens|ssd|ram|keyboard|cable|box|parts?|glass|handle|filter|plate)\b"
    r"|አዲስ\s+(?:ባትሪ|ጎማ|ስክሪን|ቀለም|ሞተር|ቻርጀር|ሽፋን|ልባስ|ማሰሪያ|ሶል|መስታወት|ሳጥን)\w*",
    re.IGNORECASE,
)


def _condition(text: str) -> str | None:
    used = _USED.search(_NOT_USED.sub(" ", text)) is not None or _AS_NEW.search(text) is not None
    part = _A_NEW_PART.search(text) is not None
    text = _A_NEW_PART.sub(" ", _AS_NEW.sub(" ", text))
    # "New Maxi Dress" says that the shop has it newly.
    # A line of its own says it of the goods, whatever the next line begins with (D-212).
    told = re.sub(r"^[^\w\n]*new[^\S\n]+(?=[A-Z])", " ", text, flags=re.MULTILINE | re.IGNORECASE)
    new = _NEW.search(told) is not None
    if used and re.search(
        r"\b(?:new\s+(?:and|&|or)\s+used|used\s+(?:and|&|or)\s+new)\b|አዲስ(?:ና|\s+እና)\s+ያገለገ",
        text,
        re.IGNORECASE,
    ):
        return None
    if part and not used and not new:
        return None  # a new battery: in what? The shop says it.
    return "used" if used else "new" if new else None


# -- sizes and colours ------------------------------------------------------------------------------

_SAYS_SIZE = r"(?:\bsizes?|\bsz|\bnumbers?|\bwaist|መጠን\w*|ቁጥር\w*|ቁጥሮ\w*|ሳይዝ\w*|ልክ(?!\s*እንደ)|ወገብ)"
_LETTER = r"(?:XXXL|XXL|XL|XS|2XL|3XL|4XL|S|M|L)"
_LETTER_ROW = re.compile(
    rf"{_LETTER}(?:[\s,/፣&|\-–]+(?:{_LETTER}|and|እና))+(?:\s*(?:only|ብቻ)\b.*)?", re.IGNORECASE
)
_SHOE_RANGE = re.compile(
    r"(?<!\d)(\d{2})\s*(?:[\-–—~]|to|እስከ)\s*(?:ቁጥር\s*)?(\d{2})(?!\d)", re.IGNORECASE
)
# "From 30 - 35: 2200 birr": a row of sizes of shoes with its price.
_ROW_WITH_A_PRICE = re.compile(
    r"(?:ከ|from\s+)?\s*(\d{2})\s*[\-–—~]\s*(\d{2})\s*\W+\s*\d[\d,]{2,}\s*(?:ብር|birr|etb)",
    re.IGNORECASE,
)
_LETTERS = {"2XL": "XXL", "3XL": "XXXL"}


def _row_of_sizes(bare: str) -> str:
    """What a line says about sizes, to the next thing that is said there."""
    if said := re.search(_SAYS_SIZE + r"\s*[:፦፡=\-–]?\s*(.*)", bare, re.IGNORECASE):
        return re.split(
            r"price|ዋጋ|colou?rs?|ቀለም|birr|ብር|etb|\("
            # What has a unit, or stands in a measure, is no size: "55 inch", "60x90", "185/65 R15", "34B".
            r"|\d[\d.]*\s*(?:cm|ሴ\.?ሜ|ሳ\.?ሜ|inch|ኢንች|\"|”|''|feet|ft|ሜትር|m\b|gb|tb|kg|ሊትር|l\b|ml)|\d+\s*[x×*]\s*\d|\d{3}\s*/|\bR\d{2}\b|\d{2}[A-Fa-f]\b",
            said[1],
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0]
    if _LETTER_ROW.fullmatch(bare):
        return bare
    span = _ROW_WITH_A_PRICE.match(bare)
    return f"{span[1]}-{span[2]}" if span else ""


def _sizes(text: str) -> tuple[str, ...]:
    """Sizes of clothes and shoes: only behind a word that says so, or as a row of them alone."""
    found: list[str] = []
    for line in text.split("\n"):
        row = _row_of_sizes(_bare(line))
        span = re.match(
            rf"\s*({_LETTER})\s*(?:[\-–—~]|to|እስከ)\s*({_LETTER})(?![A-Za-z])", row, re.IGNORECASE
        )
        if span:
            first, last = (_LETTERS.get(one.upper(), one.upper()) for one in span.groups())
            if first in LETTERS and last in LETTERS and LETTERS.index(first) < LETTERS.index(last):
                found += LETTERS[LETTERS.index(first) : LETTERS.index(last) + 1]
                continue
        for low, high in _SHOE_RANGE.findall(row):
            if 15 <= int(low) < int(high) <= 60 and int(high) - int(low) <= 20:
                found += [str(n) for n in range(int(low), int(high) + 1)]
        rest = _SHOE_RANGE.sub(" ", row)
        for one in re.findall(
            rf"(?<![\w.]){_LETTER}(?![\w.])|(?<![\d.,])\d{{2}}(?:\.5)?(?![\d.]|,\d)", rest
        ):
            if re.fullmatch(r"[\d.]+", one) and not 15 <= float(one) <= 60:
                continue
            found.append(_LETTERS.get(one.upper(), one.upper()))
    return tuple(dict.fromkeys(found))


def _sizes_of_shoes(text: str) -> tuple[str, ...]:
    """Under shoes a line of nothing but 36 37 38, or 36 - 41, says the sizes."""
    for line in text.split("\n"):
        row = re.sub(r"ብቻ|only|የቀሩ\w*|ከ(?=\d)", " ", _bare(line), flags=re.IGNORECASE)
        if span := re.fullmatch(r"\W*(\d{2})\W*(?:[\-–—~]|to|እስከ)\W*(\d{2})\W*", row):
            low, high = int(span[1]), int(span[2])
            if 15 <= low < high <= 50:
                return tuple(str(n) for n in range(low, high + 1))
        if re.fullmatch(r"\W*\d{2}(?:\W+\d{2})+\W*", row):
            found = re.findall(r"\d{2}", row)
            if all(15 <= int(one) <= 50 for one in found):
                return tuple(dict.fromkeys(found))
    return ()


_MEASURE = re.compile(
    r"^(\d{1,3}(?:\.\d{1,2})?(?:\s*[xX×*]\s*\d{1,3}(?:\.\d{1,2})?)?)\s*"
    r"(inch(?:es)?|ኢንች|cm|ሴ\.?ሜ|ሳ\.?ሜ|m|ሜትር|kg|ኪሎ|l|ሊትር|ml|ሚሊ|gb|tb)?\s*(?:\([^)]*\))?\s*[:፦፡=—–\->]*\s*"
    r"(?:\d{1,3}(?:,\d{3})+|\d{3,})\s*(?:ብር|birr|etb|br)?\.?$",
    re.IGNORECASE,
)


def _measures(text: str) -> tuple[str, ...]:
    """Two lines or more that are a measure and its price: "1.20 metres: 18,500 birr"."""
    found = []
    for line in text.split("\n"):
        row = _MEASURE.match(_bare(line))
        if row and (row[2] or re.search(r"[xX×*]", row[1])):
            found.append(" ".join(filter(None, (re.sub(r"\s*[xX×*]\s*", "x", row[1]), row[2]))))
    return tuple(dict.fromkeys(found)) if len(found) >= 2 else ()


_COLOUR_WORDS = {
    **{word.casefold(): code for code, names in COLOURS.items() for word in (code, names["en"])},
    "gray": "grey", "navy": "blue", "maroon": "red", "burgundy": "red", "cream": "beige", "golden": "gold",
}  # fmt: skip
_COLOUR_AM = {
    "ጥቁር": "black", "ነጭ": "white", "ቀይ": "red", "ሰማያዊ": "blue", "አረንጓዴ": "green", "ቢጫ": "yellow",
    "ቡናማ": "brown", "ቡኒ": "brown", "ሮዝ": "pink", "ግራጫ": "grey", "ብርቱካናማ": "orange", "ብርቱካን": "orange",
    "ሐምራዊ": "purple", "ሀምራዊ": "purple", "ወይን": "purple", "ወርቃማ": "gold", "ብርማ": "silver", "ክሬም": "beige", "ቢዥ": "beige",
    "ቤዥ": "beige", "ቤጅ": "beige", "buni": "brown", "tikur": "black", "nech": "white", "semayawi": "blue",
}  # fmt: skip


def _colours(text: str) -> tuple[str, ...]:
    """Every colour that is named. Which of them the product comes in, the shop sees and says."""
    found: list[str] = []
    # A printer prints them.
    text = re.sub(r"black\s*(?:&|and)\s*white", " ", text, flags=re.IGNORECASE)
    for word in re.findall(r"[^\W\d_]+", text):
        code = _COLOUR_WORDS.get(word.casefold()) or _COLOUR_AM.get(word.casefold())
        if code is None and is_ethiopic_char(word[0]):
            plain = re.sub(r"(?:ና|ን|ም)$", "", re.sub(r"^(?:የ|በ|ለ|ከ)(?=..)", "", word)) or word
            code = _COLOUR_AM.get(word) or _COLOUR_AM.get(plain)
        if code is not None:
            found.append(colour_kept(code))
    return tuple(dict.fromkeys(found))


_A_LIST = re.compile(r"[,/|፣፤·+]|(?<!\w)(?:or|ወይም)(?!\w)", re.IGNORECASE)
_SAYS_COLOUR = re.compile(r"(?<!\w)(?:colou?rs?|ቀለም\w*|ከለር\w*|kelem)(?!\w)", re.IGNORECASE)


_AND = re.compile(r"(?<!\w)(?:and|እና)(?!\w)|&", re.IGNORECASE)


def _comes_in(text: str) -> tuple[str, ...]:
    """Two colours or more in one list: "black, white, red", or behind "colours:"."""
    for line in text.split("\n"):
        named = _colours(line)
        if len(named) >= 2 and (
            _SAYS_COLOUR.search(line) or len(_A_LIST.findall(line)) >= len(named) - 1
        ):
            return named
    return ()


def _two_or_both(text: str) -> bool:
    """ "አረንጓዴ እና ቢጫ" on a line of its own (D-212): it may come in two colours, or have both of them. Only the
    shop knows, so it is asked; "ቀይ በነጭ" and "a red and white dress" are one thing."""
    for line in text.split("\n"):
        words = re.findall(r"[^\W\d_]+", _AND.sub(" ", line))
        joined = _AND.search(line) or any(word.endswith("ና") for word in words)
        if joined and len(_colours(line)) >= 2 and all(_colours(word) for word in words):
            return not any(word.startswith("በ") for word in words)
    return False


# -- the lines ---------------------------------------------------------------------------------------


@dataclass(slots=True)
class _Lines:
    goods: list[str] = field(default_factory=list)
    # The same lines with their signs: 💰 says that a price follows.
    signed: list[str] = field(default_factory=list)
    left_out: list[str] = field(default_factory=list)


def _without_contacts(line: str) -> tuple[str, bool]:
    cut = _LINK.sub(" ", _PHONE.sub(" ", line))
    return cut, cut != line


def _sorted_out(text: str) -> _Lines:
    """The lines about the goods, and those about the shop."""
    out = _Lines()
    for raw in text.split("\n"):
        if not raw.strip() or _RULE.match(_DECOR.sub("", raw)):
            continue
        line, had = _without_contacts(raw)
        # What is said of the shop on the same line as the goods: only that piece goes.
        pieces = re.split(r"(\s*[|•✅✔☑📞☎📍📌🏠➡👉።]\s*|\s{3,}|(?<=[.!])\s+)", line)
        kept, gone = [], had
        for at in range(0, len(pieces), 2):
            piece, sign = pieces[at], pieces[at - 1] if at else ""
            about = _ABOUT_THE_SHOP.search(piece) or _SOMEBODY.search(piece)
            if about is None and not _names_goods_or_money(piece):
                about = _PLACE.search(piece)
            if about is not None and _bare(piece):
                gone = True
                before = _bare(piece[: about.start()])
                # "Samsung A15 12,500 birr call 09…": the goods stand before the call.
                if len(split(before)) >= 3 and not _PLACE.search(before):
                    kept.append(sign + piece[: about.start()])
                continue
            kept.append(sign + piece)
        bare = _bare("".join(kept))
        bare = re.sub(rf"(?:^|\s){_MESSENGER}\s*[:፦፡\-]?\s*$", "", bare, flags=re.IGNORECASE).strip(
            " -–—=:|>,.፣፡/&"
        )
        if gone:
            out.left_out.append(" ".join(raw.split()))
        if not bare or re.fullmatch(
            r"(?:or|and|እና|ወይም|ላይ|በ|ወደ|via|on|at|by|the|\W)+", bare, re.IGNORECASE
        ):
            continue
        # "8+256 = 21,500" is a telephone with its memory and its price, and no number to call.
        if public_words.leads_elsewhere(re.sub(r"(?<!\d)\d{1,2}\s?\+\s?\d{2,4}(?!\d)", " ", bare)):
            if not gone:
                out.left_out.append(" ".join(raw.split()))
            continue
        if gone and len(split(bare)) <= 3 and not _names_goods_or_money(bare) and "|" in raw:
            continue  # "Rahel Perfume | Bole"
        out.goods.append(bare)
        out.signed.append(" ".join("".join(kept).split()))
    return out


def _names_goods_or_money(piece: str) -> bool:
    return re.search(r"\d{3}|ብር|birr|ዋጋ|price", piece, re.IGNORECASE) is not None


# -- what it is --------------------------------------------------------------------------------------


# A telephone is often called by its maker alone.
_MAKERS = {
    "iphone": "phones", "galaxy": "phones", "tecno": "phones", "itel": "phones", "infinix": "phones",
    "xiaomi": "phones", "oppo": "phones", "apple-brand": "computers",
}  # fmt: skip
# What comes after is not what is sold: "a case for iPhone", "a phone with its box".
_BESIDE = re.compile(
    r"\b(?:for|with|from|in)\b|[(,፣፤;|]|\s[\-–—]\s|(?<!\w)(?:ከነ|ከ)\w+(?:\s+\w+)?\s+ጋር|(?<!\w)ከነ|(?<!\w)ለ(?=\w{3})",
    re.IGNORECASE,
)
_A_MEASURE = re.compile(
    r"\d[\d.,x×]*\s*(?:ሚሊ\s*ሜትር|ሳ\.?ሜ|ሴ\.?ሜ|ኢንች|ሜትር|ሚሊ|ሊትር|ኪሎ|ግራም|ዋት|cm|mm|ml|kg|inch\w*|gb|tb|w|l|m)?\b"
    r"\s*(?:ውፍረት|ርዝመት|ስፋት|keys)?",
    re.IGNORECASE,
)


# Each has a second meaning that is as common in a post: ሞተር is an engine too, "balance" is in the name of
# a shoe, WiFi is what a camera has, and anything can be a gift. Such a word alone says no category.
_TWO_MEANINGS = re.compile(
    r"(?:የ|በ|ከ|ለ)?(?:ሞተር|ዋይ ?ፋይ|ወረቀት|ስጦታ|wi ?fi|balance|paper|gift|note|motor|keyboard|boxer|ቦክሰር)",
    re.IGNORECASE,
)


def _goods(words: Words, line: str) -> list[Unit]:
    return [
        unit
        for unit in words.read(_A_MEASURE.sub(" ", line))
        if unit.what == GOODS and unit.codes and not _TWO_MEANINGS.fullmatch(" ".join(unit.words))
    ]


def _families(words: Words, line: str) -> tuple[str, ...]:
    """The categories that come into question for a title. One: that is it."""
    main = _BESIDE.split(line, maxsplit=1)[0]
    main = main if split(main) else line
    makers = [
        _MAKERS[code]
        for unit in words.read(main)
        if unit.what == "brand"
        for code in unit.codes
        if code in _MAKERS
    ]
    found = [
        words.meanings[code].category or "" for unit in _goods(words, main) for code in unit.codes
    ]
    if makers and not {"electronics-accessories", "computers", "tv-and-audio"} & set(found):
        return (makers[0],)  # "Redmi Note 14" is no note
    return tuple(dict.fromkeys(filter(None, reversed(found))))


def _is_title(words: Words, line: str) -> bool:
    return any(unit.what in (GOODS, "brand") for unit in words.read(_A_MEASURE.sub(" ", line)))


_LABEL_OF_TITLE = re.compile(
    r"^(?:name|item|product|model|title|brand|type|የዕቃው\s*ስም|የእቃው\s*ስም|ስም|ዕቃ|እቃ|ሞዴል|ዓይነት|አይነት)\s*(?:[:፦፡=]|-{2,}|—)+\s*",
    re.IGNORECASE,
)
_PRICE_IN_TITLE = re.compile(
    r"\s*(?:[\-–—:|,@(]\s*)*(?:(?:price|ዋጋ\w*)\s*(?:is)?\s*[:፦፡=\-]*\s*)?(?:(?:br\.?|etb|birr|ብር)\s*)?(?<![*x×_\d.,+])\d[\d,. ]*(?:k|ሺህ?)?\s*(?:/=|/-)?\s*(?:birr|br\.?|etb|ብር)\b.*$"
    r"|\s*(?:[\-–—:|,@(]\s*)*(?:price|ዋጋ\w*)\s*(?:is)?\s*[:፦፡=\-].*$",
    re.IGNORECASE,
)


def _as_title(line: str) -> str:
    line = line[:LINE_LOOKED_AT]
    line = _HASHTAG.sub(lambda m: m[1].replace("_", " "), line)
    line = _LABEL_OF_TITLE.sub("", line)
    line = re.sub(
        r"^(?:new\s+(?:in|arrivals?)|(?:hot|big|special)\s+(?:sale|offer|deal)|sale)\s*[!:|\-–—]+\s*",
        "",
        line,
        flags=re.IGNORECASE,
    )
    line = _PRICE_IN_TITLE.sub("", line)
    line = re.sub(
        r"\b(?:for\s+sale|available|now\s+in\s+stock|in\s+stock|new\s+arrivals?|only)\b|ለሽያጭ(?:\s+የቀረበ)?|ገብቷል|አሁን\s+ገብቷል",
        " ",
        line,
        flags=re.IGNORECASE,
    )
    line = " ".join(line.split()).strip(" -–—=:|>,.፣፡!?/&")
    if len(line) > TITLE_MAX:
        line = line[:TITLE_MAX].rsplit(" ", 1)[0].strip(" -–—=:|>,.፣፡!?/&")
    return line


def _categories(words: Words, title: str, lines: Iterable[str]) -> tuple[str, ...]:
    """What the title names. When it names nothing that MarkX knows, what the other lines name; but not
    beside a maker's name, for "with charger" says nothing of a Samsung."""
    found = _families(words, title)
    if found or any(unit.what == "brand" for unit in words.read(title)):
        return found
    return tuple(dict.fromkeys(one for line in lines for one in _families(words, line)))


def _several_products(words: Words, lines: list[str]) -> bool:
    """Two lines or more that each name other goods with a price of their own; or a numbered list."""
    lines = [line[:LINE_LOOKED_AT] for line in lines]
    priced: list[str] = []
    for line in lines:
        if read_price(line).why is not Why.NONE and (
            goods := _families(words, _PRICE_IN_TITLE.sub("", line)) or _families(words, line)
        ):
            priced.append(goods[0])
    if any(one != other for one, other in pairwise(priced)):
        return True
    # A shirt at 1,500 and trousers at 1,500 are two goods also where both are clothes.
    named = [
        frozenset(code for unit in _goods(words, one) for code in unit.codes)
        for line in lines
        for one in re.split(r"(?<=[.!።])\s+", line)
        if re.search(r"\d{3}", one) and read_price(one).seen
    ]
    named = [one for one in named if one]
    if any(not one & other for one, other in pairwise(named)):
        return True
    numbered = [line for line in lines if re.match(r"\d{1,2}\s*[.)\-]\s*\D", line)]
    return len([line for line in numbered if _is_title(words, line)]) >= 2


def words_ref(text: str) -> str:
    """To tell the same words again once they are gone: nobody can read them in it."""
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def frame(texts: Iterable[str], words: Words | None = None) -> frozenset[str]:
    """The lines that stand in several posts of one shop: its name, its greeting. They are no goods. Of few
    posts twice is enough, but not for a line that names goods: two kinds of "የሴቶች ጫማ"."""
    count: dict[str, int] = {}
    many = 0
    for text in texts:
        many += 1
        for line in {_bare(line).casefold() for line in text.split("\n")} - {""}:
            count[line] = count.get(line, 0) + 1
    return frozenset(
        line
        for line, times in count.items()
        if times >= 3 or (times == 2 and many <= 4 and not (words and _is_title(words, line)))
    )


def _of_the_shop(words: Words, lines: list[str], own: frozenset[str]) -> frozenset[str]:
    """Which of these lines are the shop's own, and not about the goods. What stands in several posts may be
    the name of what is sold ("የሴቶች ጫማ" over three kinds) or something that holds for all of it (a
    warranty). So only the first line counts, and the last one; and a line that names goods only where
    another line names them too."""
    ends = {line.casefold() for line in (*lines[:1], *lines[-1:])} & own
    others = any(_is_title(words, line) for line in lines if line.casefold() not in ends)
    return frozenset(
        line.casefold()
        for line in lines
        if line.casefold() in ends and (others or not _is_title(words, line))
    )


def _heading(text: str) -> str:
    """The first line, when a line of signs stands below it: the shop's name."""
    lines = [line for line in text.split("\n") if line.strip()]
    if len(lines) > 2 and _is_rule(lines[1]) and not _is_rule(lines[0]):
        return _bare(lines[0]).casefold()
    return ""


def _is_rule(line: str) -> bool:
    return (
        _RULE.match(_DECOR.sub("", line)) is not None
        or re.fullmatch(r"[^\w\s]{4,}", line.strip()) is not None
    )


def read(text: str, words: Words, shops_own: frozenset[str] = frozenset()) -> Read:
    """What the post says. The same text is always read the same way. `shops_own`: what `frame` found."""
    text = text[:TEXT_MAX].replace("\r", "\n").replace("\u00a0", " ")
    lines = _sorted_out(text)
    own = _of_the_shop(words, lines.goods, shops_own | {_heading(text)})
    calls = {_bare(line).casefold() for line in text.split("\n") if re.search(r"[!‼❗]\W*$", line)}
    calls = {line for line in calls if not re.search(r"\d{3}", line)}
    about = [line for line in lines.goods if not _SLOGAN.match(line)]
    about = [line for line in about if line.casefold() not in own] or about
    # "Beans and meat in minutes!": a call, when other lines say what it is.
    about = [line for line in about if line.casefold() not in calls] or about
    asks: list[Ask] = []
    whole = "\n".join(lines.goods)
    price, unit = read_price_and_unit("\n".join(lines.signed))
    titles = [line for one in about if _has_a_word(line := _as_title(one))]
    title = next(
        (line for line in titles[:4] if _is_title(words, line)), titles[0] if titles else ""
    )
    if (
        price.why is Why.NONE
        and not re.search(r"\d{3}", whole)
        and not any(_is_title(words, line) for line in titles)
        and (_GREETING.search(whole) or not title)
    ):
        return Read(left_out=tuple(lines.left_out), description=whole, asks=(Ask.NO_GOODS,))
    if _SOLD.search(whole):
        asks.append(Ask.SOLD)
    several = _several_products(words, about)
    if several:
        asks.append(Ask.SEVERAL)
    if price.why is not None:
        asks.append(
            {Why.NONE: Ask.PRICE, Why.SEVERAL: Ask.PRICES, Why.UNCLEAR: Ask.PRICE_UNCLEAR}[
                price.why
            ]
        )
    if not title:
        asks.append(Ask.TITLE)
    # What does not stand in the words any more, the shop sees.
    lines.left_out += [line for line in lines.goods if line.casefold() in own]
    categories = _categories(words, title, titles)
    category = categories[0] if len(categories) == 1 and not several else None
    if category is None:
        asks.append(Ask.CATEGORY)
    comes_in = _comes_in(whole)
    if not comes_in and _two_or_both(whole):
        asks.append(Ask.COLOURS)
    return Read(
        title=title,
        description=_described(lines.goods, title, own, unit.value),
        price_santim=None if several else price.santim,
        unit=units.Unit.PIECE.value if several else unit.value,
        prices=price.seen,
        category=category,
        categories=categories,
        condition=_condition(whole),
        sizes=_sizes(whole)
        or (_sizes_of_shoes(whole) if "shoes" in categories else ())
        or _measures(whole),
        colours=_colours(whole),
        comes_in=comes_in,
        left_out=tuple(lines.left_out),
        asks=tuple(asks),
    )


def _has_a_word(line: str) -> bool:
    """One Amharic letter is a whole syllable: ሻሽ is a scarf."""
    letters = re.findall(r"[^\W\d_]", line)
    return len(letters) >= (2 if any(is_ethiopic_char(one) for one in letters) else 3)


def _only_a_price(line: str, unit: str) -> bool:
    """The price has its own place, and in the words it would be wrong after the next change."""
    line = without_the_unit(line, unit)
    return bool(read_price(line).seen) and not _has_a_word(_as_title(line))


def _described(lines: list[str], title: str, own: frozenset[str], unit: str) -> str:
    """The words of the shop, without its own name and without a first line that is the title."""
    kept = [line for line in lines if line.casefold() not in own and not _only_a_price(line, unit)]
    if len(kept) > 1 and kept[0] == title:
        kept = kept[1:]
    return "\n".join(kept)
