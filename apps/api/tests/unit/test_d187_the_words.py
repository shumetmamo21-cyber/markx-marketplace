"""One name for each thing in Amharic: docs/AMHARIC_WORDS.md, rules a to e (D-187).

Every Amharic text that a buyer, a shop or staff can meet is looked at, and the drafts of the
rules. The words that the search knows are what people type, and stay as they are."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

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


TEXTS = _texts()
# What must not stand anywhere, by the letter of the rule.
NEVER = {
    "a: a lower price": r"(?<!የዋጋ )ቅና[ሽሾሹሻሺሼ]",
    "b: a shop that takes a break exists": r"እንደሌለ (?:መዝግ|ተመዝግ|ይመዘግ|ይቆጠ)|«?የለንም|አንኖርም|እንደማይኖሩ|የሌለ ሱቅ|ሱቁ? አሁን የለም",
    "c: the cart": r"ጋሪ",
    "e: a link": r"ማስፈንጠሪያ|አገናኞ|አገናኙ[ንት]?\b",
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
# MarkX's fee, however it is said.
FEE = re.compile(r"\bfees?\b", re.I)


@pytest.mark.parametrize("rule", NEVER)
def test_a_word_that_says_something_else_stands_nowhere(rule: str) -> None:
    wrong = re.compile(NEVER[rule])
    found = [
        (am, en)
        for am, en in TEXTS
        if wrong.search(am) and not (rule.startswith("a:") and LOWER.search(en))
    ]
    assert found == []


def test_to_answer_is_not_to_give_back() -> None:
    """d. መመለስ stands where money or goods go back, or somebody comes back."""
    found = [
        (am, en)
        for am, en in TEXTS
        if en and GIVES_BACK.search(am) and not MONEY_OR_GOODS.search(en)
    ]
    assert found == []


def test_an_answer_is_called_an_answer() -> None:
    """d. Where the English answers, the Amharic has the word for it."""
    answers = re.compile(r"\b(?:not|to|has|have|must|can|please|until it|shop) answer(?:ed|s)?\b")
    found = [(am, en) for am, en in TEXTS if answers.search(en) and "መልስ" not in am]
    assert found == []


def test_the_fee_of_markx_carries_its_name() -> None:
    """e. A text about MarkX's fee has the name MarkX beside ክፍያ."""
    found = [
        (am, en)
        for am, en in TEXTS
        if FEE.search(en) and re.search("ክፍያ", am) and "ማርክኤክስ" not in am
    ]
    assert found == []


def test_the_way_to_the_order_is_no_payment() -> None:
    """e. Nobody pays at the checkout."""
    found = [
        (am, en)
        for am, en in TEXTS
        if re.search(r"\bcheckout\b", en, re.I)
        and "ክፍያ" in am
        and "Protected checkout" not in en  # a payment through a provider: Release 2
    ]
    assert found == []


def test_the_list_of_the_words_is_where_a_session_looks_for_it() -> None:
    root = API.parent.parent
    words = (root / "docs/AMHARIC_WORDS.md").read_text(encoding="utf-8")
    for word in ("አቅርቦት", "ለጊዜው ዝግ ነው", "ቅርጫት", "መልስ መስጠት", "ሊንክ", "የማስረከቢያ ኮድ", "የማርክኤክስ ክፍያ"):
        assert word in words
    assert "docs/AMHARIC_WORDS.md" in (root / "AGENTS.md").read_text(encoding="utf-8")
