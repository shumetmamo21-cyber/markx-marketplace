"""D-169: the words of the market: roots, sounds, the list itself, and what a name names."""

from __future__ import annotations

import itertools
from dataclasses import replace

import pytest

from markx.core.ethiopic import is_ethiopic_char, normalize_text
from markx.search.vocabulary import together
from markx.search.words import (
    AROUND,
    GOODS,
    WHAT,
    Meaning,
    Words,
    distance,
    nearest,
    root,
    shipped,
    split,
)  # fmt: skip


@pytest.fixture(scope="module")
def words() -> Words:
    return Words(shipped())


@pytest.mark.parametrize(
    ("one", "others"),
    [
        ("ጫማ", ["ጫማዎች", "የጫማ", "ጫማው", "ጫማዎቹ", "ለጫማ", "ጫማዎችን", "ጫማና"]),
        ("ስልክ", ["ስልኮች", "የስልክ", "ስልኩ", "ስልኮቹን", "ከስልክ"]),
        ("ወንበር", ["ወንበሮች", "የወንበር", "ወንበሩ"]),
        ("ሴት", ["ሴቶች", "የሴቶች", "ለሴቶች"]),
        ("በር", ["በሮች", "የበር", "የበሮች"]),
        ("ቡና", ["የቡና", "ለቡና"]),
        ("shoe", ["shoes"]), ("battery", ["batteries"]), ("dress", ["dresses"]),
        ("knife", ["knives"]), ("box", ["boxes"]), ("cookie", ["cookies"]),
    ],
)  # fmt: skip
def test_a_word_with_its_small_beginnings_and_endings_is_one(one: str, others: list[str]) -> None:
    assert {root(normalize_text(other)) for other in others} == {root(normalize_text(one))}


def test_words_that_only_look_alike_stay_two() -> None:
    for one, other in [("ቡና", "ቡናማ"), ("ፍሬ", "ፍሬን"), ("ከበሮ", "በር"), ("glass", "glasses frame")]:
        assert root(normalize_text(one)) != root(normalize_text(other)), (one, other)


def test_the_list_holds_five_hundred_kinds_of_goods_from_every_category(words: Words) -> None:
    meanings = shipped()
    goods = [one for one in meanings.values() if one.what == GOODS]
    assert len(goods) >= 500
    in_all_three = [one for one in goods if one.english and one.amharic and one.latin]
    assert len(in_all_three) >= 500
    leaves = {
        "phones", "computers", "tv-and-audio", "electronics-accessories", "clothing", "shoes",
        "bags-and-jewellery", "traditional-clothing", "furniture", "kitchen", "home-decor",
        "skin-and-hair-care", "perfume", "car-parts", "motorbikes-and-bicycles",
        "handmade-and-crafts", "books-and-stationery", "sports-and-outdoors", "baby-and-kids",
        "other", "ebooks-and-documents", "digital-photos-and-art", "music-and-audio",
        "software-keys-and-codes",
    }  # fmt: skip
    assert leaves <= {one.category for one in goods}
    around = {one.what for one in meanings.values()} & set(AROUND)
    assert around == set(AROUND)
    for one in meanings.values():
        assert one.what in WHAT
        assert set(one.broader) <= set(meanings), one.code
        assert one.code not in words.above(one.broader), one.code
        assert all(not is_ethiopic_char(char) for term in one.latin for char in term), one.code
        assert all(any(map(is_ethiopic_char, term)) for term in one.amharic), one.code
        assert all(1 <= len(split(term)) <= 5 for _, term in one.terms()), one.code


def test_a_word_of_two_meanings_brings_no_wrong_goods(words: Words) -> None:
    """Every word of the list that has two meanings is named here, so that a new one is seen."""
    seen: dict[str, set[str]] = {}
    for one in shipped().values():
        if one.what in ("head", "filler"):
            continue
        for _, term in one.terms():
            seen.setdefault(" ".join(root(word) for word in split(term)), set()).add(one.code)
    both = {
        term: codes
        for term, codes in seen.items()
        if len(codes) > 1 and not any(a in words.above([b]) for a, b in itertools.permutations(codes, 2))
    }  # fmt: skip
    assert set(both) <= KNOWN, sorted(set(both) - KNOWN)
    # A dinner set is not for women; a silk scarf is no phone; and the other way round.
    for typed, meant in {
        "dinner set": "plate", "silk scarf": "scarf", "set chama": "shoe", "samsung silk": "phone",
    }.items():  # fmt: skip
        (head,) = words.heads(words.read(typed))
        assert head.codes == (meant,), typed


KNOWN = {
    # One is a thing and the other says of what or for whom: the words beside it decide.
    "silk", "set", "suf", "ሱፍ", "ሶላር", "soler", "መስታወት", "ጎማ", "ሸክላ", "እጅ ተሰራ", "ጌም", "ቤት", "short", "orange",
    # An English word and its plural that are two things: taken exactly as they are written.
    "dish", "pant", "glass", "slide",
    # Goods that go by the same word, and stand side by side.
    "ነጠላ ጫማ", "netela chama", "ቢሮ እቃ", "ምግብ እቃ", "ጁስ ማሽን", "seramik", "ስጦታ እቃ", "መወልወያ", "ሰርግ ካርድ ዲዛይን",
}  # fmt: skip


def test_a_plural_that_is_another_thing(words: Words) -> None:
    for typed, meant in {
        "glasses": "eyewear", "glass": "drinking-glass", "dish": "satellite-dish",
        "dishes": "plate", "shorts": "shorts", "በቆሎ": "corn", "ቆሎ": "kolo",
    }.items():  # fmt: skip
        assert words.read(typed)[0].codes == (meant,), typed


@pytest.mark.parametrize(
    ("name", "is_a", "is_no"),
    [
        ("Phone charger", "charger", "phone"), ("የስልክ ቻርጀር", "charger", "phone"),
        ("Charger for Samsung phone", "charger", "phone"), ("ቻርጀር ለስልክ", "charger", "phone"),
        ("Office chair, black leather", "furniture", "leather-craft"),
        ("የሴቶች ሽቶ የአበባ መዓዛ ያለው", "perfume", "flower"), ("Pair of shoes", "shoe", "bag"),
        ("Dining table with 6 chairs", "table", "chair"), ("የምግብ ጠረጴዛ ከ6 ወንበሮች ጋር", "table", "chair"),
        ("Cookbook of Ethiopian dishes", "book", "plate"), ("Basmati rice 5 kg bag", "rice", "bag"),
        ("ባለ ቁልፍ ስልክ ሁለት ሲም የሚይዝ", "phone", "sim-card"),
    ],
)  # fmt: skip
def test_a_thing_is_what_its_name_says(words: Words, name: str, is_a: str, is_no: str) -> None:
    kinds, says = words.kinds_of(name)
    assert says
    assert is_a in kinds
    assert is_no not in kinds


def test_a_name_that_says_something_else_says_nothing(words: Words) -> None:
    assert words.kinds_of("TV bracket thing") == (set(), True)
    assert words.kinds_of("Samsung Galaxy A16") == (set(), False)
    # Apple is a brand here, and no fruit.
    assert words.kinds_of("Apple iPhone 13", "Apple") == (set(), False)


@pytest.mark.parametrize(
    ("typed", "meant"),
    [
        ("chargr", "charger"), ("fone", "phone"), ("wenbr", "ወንበር"), ("yesetoch", "women"),
        ("cahma", "ጫማ"), ("bycicle", "bicycle"), ("ላፕቶብ", "ላፕቶፕ"),
    ],
)  # fmt: skip
def test_a_small_mistake_is_understood(words: Words, typed: str, meant: str) -> None:
    (unit,) = words.read(typed, near=True)
    (right,) = words.read(meant)
    assert set(unit.codes) & set(right.codes)


def test_a_word_far_away_is_not_guessed() -> None:
    assert nearest("learn", ["yarn"], english={"yarn"}) == []
    assert distance("fan", "phone") > 0.2
    assert nearest("qwrtz", ["shoe", "ጫማ", "charger"]) == []


def test_what_staff_wrote_wins() -> None:
    ours = Meaning("sandal", GOODS, "shoes", ("shoe",), ("sandals",), ("ነጠላ ጫማ", "ሸበጥ"), ())
    both = together([ours])
    assert both["sandal"] is ours
    # A word that staff gave to it belongs to it alone now; one that both had stays with both.
    assert {"ነጠላ ጫማ", "ሸበጥ"} <= set(shipped()["slipper"].amharic)
    assert "ሸበጥ" not in both["slipper"].amharic
    assert "ነጠላ ጫማ" in both["slipper"].amharic


def test_a_line_that_is_saved_as_it_was_changes_nothing(words: Words) -> None:
    for one in shipped().values():
        assert together([one]) == shipped(), one.code


def test_a_correction_takes_no_word_of_the_same_root() -> None:
    """Glasses are for the eyes: whoever adds a word there leaves the glass to drink from."""
    eyewear = shipped()["eyewear"]
    more = replace(eyewear, english=(*eyewear.english, "readers"))
    assert together([more])["drinking-glass"] == shipped()["drinking-glass"]


def test_a_lone_s_is_a_word_and_none_beside_another() -> None:
    assert split("s") == ["s"]
    assert split("women's shoes") == ["women", "shoes"]
