"""One name for each thing in Amharic: docs/AMHARIC_WORDS.md, rules a to e (D-187).

Every Amharic text that a buyer, a shop or staff can meet is looked at, and the drafts of the
rules. The words that the search knows are what people type, and stay as they are."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from markx.core.brand import BRAND_AM, named

API = Path(__file__).resolve().parents[2]
SEARCH_WORDS = 6


def _texts() -> list[tuple[str, str]]:
    """(Amharic, English) of every text of the list, and each line of a draft."""
    listed = json.loads((API / "markx/amharic/texts.json").read_text(encoding="utf-8"))
    found = [(one["am"], one["en"]) for one in listed if one["part"] != SEARCH_WORDS]
    for draft in sorted((API / "markx/rules/drafts").glob("*.am.md")):
        found += [(line, "") for line in draft.read_text(encoding="utf-8").splitlines() if line]
    assert len(found) > 4000
    return found


TEXTS = named(_texts())
# What must not stand anywhere, by the letter of the rule, also in a draft.
NEVER = {
    "a: a lower price": r"(?<!የዋጋ )ቅና[ሽሾሹሻሺሼ]",
    "b: a shop that takes a break exists": r"እንደሌለ (?:መዝግ|ተመዝግ|ይመዘግ|ይቆጠ)|እንደሌሉ|«?የለንም|አንኖርም|እንደማይኖሩ|የሌለ ሱቅ"
    r"|(?:ሱቁ|ይህ ሱቅ) (?:አሁን |ለጥቂት ቀናት )?የለም",
    "c: the cart": r"ጋሪ",
    "d: to give back, for to answer": r"የመመለሻ ጊዜ|ካልመለሰ[^ው]|አልመለሱ?ም[።፤፣ ]|እስኪመልስ|(?<!ገንዘቡን )ሲመልስ[። ]|ይመልስልዎታል",
    "e: a link": r"ማስፈንጠሪያ|አገናኞ|አገናኙ[ንት]?\b|አገናኝ (?:ላክ|ይላኩ|ቅዳ|ይቅዱ)|(?:ዝዎ|ርቱ|ሱቁ|ገጹ|ቅዎ) አገናኝ",
    "e: the code at the door": r"የርክክብ ኮድ|በደጃፍ የሚሰጥ",
    "e: the price of a delivery": r"የማድረሻ(?:ው)? ክፍያ",
    "a list is no goods": r"ዝርዝሩን ያትሙ|የራሴ ዝርዝሮች|ዕቃ ይዘርዝሩ",
}
# Where the English speaks of a price that really was made lower.
LOWER = re.compile(r"discount|price drop|lower price|reduced|price fell", re.I)
# መመለስ in the sense of "to answer".
GIVES_BACK = re.compile(
    r"(?<!አ)ይመልሳሉ?[።፤፣ ]|አልመለሱ?ም|እስኪመልስ|ለመመለስ|የመመለሻ ጊዜ|የመለሱ(?:ት|ላቸው)|ይመልሱ(?:ላቸው)?[።፤፣ ]"
)
MONEY_OR_GOODS = re.compile(
    r"money|refund|return|give .* back|gave .* back|goods? back|give it back|takes? it back"
    r"|come back|comes? back|bring|brought|back to|\bback\b",
    re.I,
)
# A word that must stand in the Amharic wherever its English stands. What makes the English mean
# something else is named beside it.
MUST: dict[str, tuple[str, str, str]] = {
    "a: an offer": (r"\b(?:an|your|the|this|that) offers?\b(?! what)|^Offers?\b", r"አቅርቦ", r"shop's offer for order|shop's offer is not|shop's offer waits"),
    "b: a shop that takes a break": (r"\bis away\b|\bare away\b|taking a break|takes a break", r"ለጊዜው", r"$^"),
    "c: the cart": (r"\bcarts?\b", r"ቅርጫ", r"$^"),
    "d: to answer": (r"\b(?:not|to|has|have|must|can|please|until it|shop) answer(?:ed|s)?\b", r"(?<!ይ)መልስ|መልሶ", r"$^"),
    "e: a link": (r"\b(?:a|the|this|that|your|its|with|new|one|by) links?\b", r"ሊንክ|ሊንኩ|ሊንኮ", r"$^"),
    "e: the code at the door": (r"handover code|code for the door|code at the door", r"ማስረከቢያ", r"$^"),
    "e: the checkout": (r"\bcheckout\b", r"ማዘዣ|ማዘዝ|ሲያዝዙ|ትዕዛዝ|ሲገዙ|ማዘዣው", r"Protected checkout"),
}  # fmt: skip


@pytest.mark.parametrize("rule", NEVER)
def test_a_word_that_says_something_else_stands_nowhere(rule: str) -> None:
    wrong = re.compile(NEVER[rule])
    found = [
        (am, en)
        for am, en in TEXTS
        if wrong.search(am) and not (rule.startswith("a:") and LOWER.search(en))
    ]
    assert found == []


@pytest.mark.parametrize("rule", MUST)
def test_the_word_of_the_list_stands_where_its_english_does(rule: str) -> None:
    english, amharic, otherwise = (re.compile(one, re.I) for one in MUST[rule])
    found = [
        (am, en)
        for am, en in TEXTS
        if english.search(en) and not otherwise.search(en) and not amharic.search(am)
    ]
    assert found == []


def test_a_lower_price_is_said_only_of_one() -> None:
    """a. Not «የዋጋ ቅናሽ» for an offer either."""
    found = [(am, en) for am, en in TEXTS if en and "ቅናሽ" in am and not LOWER.search(en)]
    assert found == []


def test_to_answer_is_not_to_give_back() -> None:
    """d. መመለስ stands where money or goods go back, or somebody comes back."""
    found = [
        (am, en)
        for am, en in TEXTS
        if en and GIVES_BACK.search(am) and not MONEY_OR_GOODS.search(en)
    ]
    assert found == []


def _fees_without_the_name(am: str) -> int:
    """How often ክፍያ stands without «የማርክኤክስ» right before it. «ማርክኤክስ … ምንም ክፍያ አይወስድም» names it too."""
    rest = am.replace(f"የ{BRAND_AM} ክፍያ", "").replace(f"የ{BRAND_AM} የክፍያ", "")
    rest = re.sub(rf"{BRAND_AM}[^።፤፦]*ክፍያ", "", rest)
    return rest.count("ክፍያ")


def test_the_fee_of_markx_carries_its_name() -> None:
    """e. In a text about MarkX's fee and about no payment, every ክፍያ has the name beside it."""
    found = [
        (am, en)
        for am, en in TEXTS
        if re.search(r"\bfees?\b", en, re.I)
        and not re.search(r"pay|paid", en, re.I)
        and _fees_without_the_name(am)
    ]
    assert found == []
    # And where a payment is spoken of besides, the fee has its name at least once.
    assert [
        (am, en)
        for am, en in TEXTS
        if re.search(r"\bfees?\b", en, re.I) and "ክፍያ" in am and f"የ{BRAND_AM} ክፍያ" not in am
        and _fees_without_the_name(am)
    ] == []  # fmt: skip


def test_the_way_to_the_order_is_no_payment() -> None:
    """e. Nobody pays at the checkout."""
    found = [
        (am, en)
        for am, en in TEXTS
        if (re.search(r"\bcheckout\b", en, re.I) or en == "Continue")
        and "ክፍያ" in am
        and "Protected checkout" not in en  # a payment through a provider: Release 2
    ]
    assert found == []


@pytest.mark.parametrize(
    ("rule", "wrong"),
    [
        ("a: a lower price", "ቅናሽ ጨምር"), ("b: a shop that takes a break exists", "ይህ ሱቅ የለም። ነገ ይመለሳል።"),
        ("b: a shop that takes a break exists", "ሱቁ ለጥቂት ቀናት የለም"),
        ("b: a shop that takes a break exists", "ከዚያ እንደሌሉ ይናገሩ"), ("c: the cart", "ወደ ጋሪ ጨምር"),
        ("d: to give back, for to answer", "ሱቁ ካልመለሰ ይሰረዛል"),
        ("d: to give back, for to answer", f"{BRAND_AM} ይመልስልዎታል"), ("e: a link", "የትዕዛዝዎ አገናኝ"),
        ("e: a link", "አገናኝ ላክ"), ("e: the code at the door", "የርክክብ ኮድዎ"),
    ],
)  # fmt: skip
def test_the_test_itself_sees_a_wrong_word(rule: str, wrong: str) -> None:
    assert re.search(NEVER[rule], wrong)


def test_the_list_of_the_words_is_where_a_session_looks_for_it() -> None:
    root = API.parent.parent
    words = (root / "docs/AMHARIC_WORDS.md").read_text(encoding="utf-8")
    for word in (
        "አቅርቦት",
        "ለጊዜው ዝግ ነው",
        "ቅርጫት",
        "መልስ መስጠት",
        "ሊንክ",
        "የማስረከቢያ ኮድ",
        "የ[[brand:am]] ክፍያ",
    ):
        assert word in words
    assert "docs/AMHARIC_WORDS.md" in (root / "AGENTS.md").read_text(encoding="utf-8")
