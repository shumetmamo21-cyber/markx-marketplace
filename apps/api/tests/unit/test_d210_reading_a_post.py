"""D-210: what MarkX reads in a shop's own post.

`tests/data/posts.jsonl` holds 306 posts as shops here write them, of 47 shops that do not exist, more
than half of them in Amharic, with faults and traps. Somebody who did not know how MarkX reads wrote them,
and wrote beside each what a person reads in it. The first 192 were the measure while the reader was made.
The others came afterwards: D-210 says how many of them were right the first time.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from markx.core.public_words import leads_elsewhere
from markx.posts.prices import Why, read_price
from markx.posts.reading import Ask, Read, frame, read
from markx.search.words import Words, shipped

WORDS = Words(shipped())
POSTS: list[dict[str, Any]] = [
    json.loads(line)
    for line in (Path(__file__).parent.parent / "data" / "posts.jsonl")
    .read_text("utf-8")
    .splitlines()
]


@pytest.fixture(scope="module")
def reads() -> list[tuple[dict[str, Any], Read]]:
    of_shop: dict[str, list[str]] = {}
    for post in POSTS:
        of_shop.setdefault(post["shop"], []).append(post["text"])
    own = {shop: frame(texts, WORDS) for shop, texts in of_shop.items()}
    return [(post, read(post["text"], WORDS, own[post["shop"]])) for post in POSTS]


def _birr(amount: float | None) -> int | None:
    return None if amount is None else round(amount * 100)


def test_no_price_is_read_wrong(reads: list[tuple[dict[str, Any], Read]]) -> None:
    """Where a person sees one price, MarkX reads that one or asks. Where there is none, or two, or one
    that can mean two things, it asks."""
    wrong = [
        (post["id"], said.price_santim, post["price_birr"])
        for post, said in reads
        if said.price_santim is not None and said.price_santim != _birr(post["price_birr"])
    ]
    assert wrong == []
    for post, said in reads:  # what the price is for (D-215)
        assert said.unit == (post.get("unit", "piece") if said.price_santim else "piece"), post[
            "id"
        ]
    clear = [(post, said) for post, said in reads if post["price_birr"] is not None]
    # MarkX asks more often since the review: whatever other number could be a price makes it a question.
    assert sum(said.price_santim is not None for _, said in clear) >= 0.81 * len(clear)
    asks = {Ask.PRICE, Ask.PRICES, Ask.PRICE_UNCLEAR, Ask.NO_GOODS, Ask.SEVERAL}
    assert all(said.price_santim is not None or asks & set(said.asks) for _, said in reads)


def test_most_titles_and_categories_are_right_and_the_rest_is_asked(
    reads: list[tuple[dict[str, Any], Read]],
) -> None:
    one = [(post, said) for post, said in reads if post["products"] == 1]
    titles = sum(
        all(word.casefold() in said.title.casefold() for word in post["title_words"])
        for post, said in one
    )
    assert titles >= 0.94 * len(one)
    known = [(post, said) for post, said in one if post["category"]]
    right = sum(said.category in (post["category"], *post["also_category"]) for post, said in known)
    asked = sum(said.category is None for _, said in known)
    assert right >= 0.7 * len(known)
    assert len(known) - right - asked <= 0.06 * len(known)
    assert all((said.category is None) == (Ask.CATEGORY in said.asks) for _, said in one)


def test_several_products_are_never_one(reads: list[tuple[dict[str, Any], Read]]) -> None:
    for post, said in reads:
        if post["products"] > 1:
            assert said.price_santim is None, post["id"]
            assert said.asks, post["id"]


def test_no_number_no_name_and_no_link_stays_in_the_words(
    reads: list[tuple[dict[str, Any], Read]],
) -> None:
    for post, said in reads:
        assert not leads_elsewhere(said.description), (post["id"], said.description)
        assert not leads_elsewhere(said.title), post["id"]
        # What was taken out, the shop reads.
        if leads_elsewhere(post["text"]):
            assert said.left_out, post["id"]


@pytest.mark.parametrize(
    ("words", "birr"),
    [
        ("12,500 ብር", 12_500), ("Price 12500 birr", 12_500), ("12.5k", 12_500), ("ዋጋ፦ 12,500", 12_500),
        ("ዋጋ፦12 500 ብር", 12_500), ("12.500 birr", 12_500), ("💰6500", 6_500), ("Br. 950", 950),
        ("1,200/= birr", 1_200), ("ዋጋ 12 ሺህ", 12_000), ("Price: 1.5 million birr", 1_500_000),
        ("18k gold ring, 9,000 birr", 9_000), ("128GB 8GB RAM\n4500 ብር", 4_500),
        ("size 42, 2,500 ETB", 2_500), ("ዋጋ 1,500 ብር ፣ ስም ለማተም +300 ብር", 1_500),
        ("46,500 ብር\nዴሊቨሪ 200 ብር", 46_500),
    ],
)  # fmt: skip
def test_prices_as_people_write_them_here(words: str, birr: int) -> None:
    assert read_price(words).santim == birr * 100


@pytest.mark.parametrize(
    ("words", "why", "seen"),
    [
        ("0911 00 23 45", Why.NONE, ()), ("iPhone 13 128GB", Why.NONE, ()),
        ("ከ 45,000 ወደ 42,000 ብር", Why.SEVERAL, (45_000, 42_000)),
        ("old price 5,000 birr, new price 4,000 birr", Why.SEVERAL, (5_000, 4_000)),
        ("from 2,500 birr", Why.UNCLEAR, (2_500,)), ("2,500 ብር ጀምሮ", Why.UNCLEAR, (2_500,)),
        ("850 ብር በኪሎ", Why.UNCLEAR, (850,)), ("1O00 ብር", Why.UNCLEAR, ()), ("ዋጋ 35 ብር", Why.UNCLEAR, ()),
        ("price in inbox", Why.NONE, ()), ("16000", Why.NONE, (16_000,)),
        ("ke 9000 br jemro be ken", Why.UNCLEAR, (9_000,)), ("12,50 birr", Why.UNCLEAR, ()),
    ],
)  # fmt: skip
def test_what_can_mean_two_things_is_asked(words: str, why: Why, seen: tuple[int, ...]) -> None:
    price = read_price(words)
    assert (price.santim, price.why) == (None, why)
    assert price.seen == tuple(one * 100 for one in seen)


# -- what an independent reviewer wrote to lead it astray ------------------------------------------------

TRAPS: list[dict[str, Any]] = [
    json.loads(line)
    for line in (Path(__file__).parent.parent / "data" / "posts_with_traps.jsonl")
    .read_text("utf-8")
    .splitlines()
]


def test_no_trap_makes_it_read_a_wrong_price() -> None:
    """171 posts full of ranges, old prices, prices for a part, other money and half written numbers. Of
    the first version 27 were read wrong; each is asked about now."""
    wrong = [
        (post["text"], said.price_santim)
        for post in TRAPS
        if (said := read(post["text"], WORDS)).price_santim not in (None, _birr(post["price_birr"]))
    ]
    assert wrong == []
    # And what the price is for (D-215): nothing is sold by the kilo that is not.
    for post in TRAPS:
        said = read(post["text"], WORDS)
        assert said.unit == (post.get("unit", "piece") if said.price_santim else "piece"), post
    clear = [post for post in TRAPS if post["price_birr"] is not None]
    read_ = [post for post in clear if read(post["text"], WORDS).price_santim is not None]
    assert len(read_) >= 0.8 * len(clear)


@pytest.mark.parametrize(
    ("words", "condition"),
    [
        ("iPhone 11 128GB like new\n32,000 birr", "used"),
        ("iPhone 11 almost new, 6 months old\n32,000 birr", "used"),
        ("iPhone 11 ልክ እንደ አዲስ ነው\n32,000 ብር", "used"),
        ("Sofa 2 years old, new cover\n32,000 birr", "used"),
        ("Open box Samsung S22\n42,000 birr", "used"),
        ("iPhone 11, new battery\n32,000 birr", None),
        ("iPhone 15 brand new, sealed\n92,000 birr", "new"),
        ("አዲስ ፍሪጅ\n32,000 ብር", "new"),
        ("Toy for 2 years old, new\n900 birr", "new"),
    ],
)
def test_like_new_is_not_new(words: str, condition: str | None) -> None:
    assert read(words, WORDS).condition == condition


@pytest.mark.parametrize(
    ("words", "title", "sizes"),
    [
        ("ፍራሽ 120*190*25\nዋጋ 7,500 ብር", "ፍራሽ 120*190*25", ()),
        ("Mattress *120*190* 7,500 birr", "Mattress 120*190", ()),
        ("*Samsung TV*\nSize 55 inch\n48,000 ብር", "Samsung TV", ()),
        ("iPhone 7 ልክ እንደ አዲስ 32GB\n9,500 ብር", "iPhone 7 ልክ እንደ አዲስ 32GB", ()),
        ("Bra size 34B 36C\n700 birr", "Bra size 34B 36C", ()),
        ("Tyre size 185/65 R15\n6,200 birr", "Tyre size 185/65 R15", ()),
        ("ጫማ\nቁጥር 39፣40፣41\nዋጋ 2,200", "ጫማ", ("39", "40", "41")),
    ],
)
def test_measures_stay_what_they_are(words: str, title: str, sizes: tuple[str, ...]) -> None:
    said = read(words, WORDS)
    assert (said.title, said.sizes) == (title, sizes)


def test_two_goods_at_one_price_are_two() -> None:
    for words in (
        "የወንዶች ሸሚዝ 1,500 ብር\nየወንዶች ሱሪ 1,500 ብር", "Bag 1,500 ብር. Shoes 1,500 ብር",
    ):  # fmt: skip
        said = read(words, WORDS)
        assert Ask.SEVERAL in said.asks
        assert said.price_santim is None


def test_a_name_that_several_posts_share_stays_the_name_of_the_goods() -> None:
    both = ["የሴቶች ጫማ\nጥቁር ቆዳ\nዋጋ 2,300 ብር", "የሴቶች ጫማ\nቀይ ሱፍ\nዋጋ 2,500 ብር"]
    own = frame(both, WORDS)
    assert [read(one, WORDS, own).title for one in both] == ["የሴቶች ጫማ"] * 2
    # The shop's own name and its greeting are no goods, and the shop sees that they were left out. What
    # holds for all its goods stays with each.
    many = [
        f"Abol Trading\nNokia 10{n}\nዋስትና 1 ዓመት\nዋጋ 1,5{n}0 ብር\nእግዚአብሔር ይስጥልን" for n in range(4)
    ]
    own = frame(many, WORDS)
    for n, one in enumerate(many):
        said = read(one, WORDS, own)
        assert said.title == f"Nokia 10{n}"
        assert "ዋስትና 1 ዓመት" in said.description
        assert {"Abol Trading", "እግዚአብሔር ይስጥልን"} <= set(said.left_out)
        assert "Abol" not in said.description


@pytest.mark.parametrize(
    ("words", "title", "birr"),
    [
        ("Samsung refrigerator 54,000 birr", "Samsung refrigerator", 54_000),
        ("Silk nightgown\n1,800 birr", "Silk nightgown", 1_800),
        ("TV big screen\n78,000 ብር", "TV big screen", 78_000),
        ("iPhone lightning\n900 birr", "iPhone lightning", 900),
        ("Miss Dior 4,500 birr", "Miss Dior", 4_500),
        ("Mr Price shirt 900 birr", "Mr Price shirt", 900),
        (
            "Toyota Corolla one owner clean\n1,650,000 birr",
            "Toyota Corolla one owner clean",
            1_650_000,
        ),
        ("የቤት ካርታ ባለቤትነት ማረጋገጫ ያለው\n5,000,000 ብር", "የቤት ካርታ ባለቤትነት ማረጋገጫ ያለው", 5_000_000),
        ("Infinix Hot 40i 8+256 = 21,500 Birr", "Infinix Hot 40i 8+256", 21_500),
        ("Samsung 43 inch 4K TV\n14,000 birr", "Samsung 43 inch 4K TV", 14_000),
    ],
)
def test_goods_are_no_names_of_people(words: str, title: str, birr: int) -> None:
    """ "Refrigerator" has an "ig" in it, and "8+256 = 21,500" the digits of a telephone number."""
    said = read(words, WORDS)
    assert (said.title, said.price_santim) == (title, birr * 100)


def test_two_telephones_with_two_prices_are_asked_about() -> None:
    assert read("ThinkPad T480 41k, T490 46k", WORDS).price_santim is None


@pytest.mark.parametrize("line", ["Telegram abebe_shop", "ወ/ሮ ሰላም ጋር", "ባለቤት አበበ ከበደ"])
def test_nobodys_name_stays_in_the_words(line: str) -> None:
    said = read(f"የሴቶች ቦርሳ\n1,500 ብር\n{line}", WORDS)
    assert line not in said.description
    assert line in said.left_out


@pytest.mark.parametrize(
    "words",
    [
        "1 ዋጋ " * 700, "ዋጋ" + ":" * 2_000 + "1 " * 1_000, "0 " * 2_000, "a " * 2_000, "- " * 2_000,
        "1,000 ብር\n" * 400, "( " * 2_000, "size 40-41 " * 400, "ሁለት ሺህ " * 500, " " * 4_000 + "x",
    ],
)  # fmt: skip
def test_no_post_holds_up_the_worker(words: str) -> None:
    """Some of these took half a minute each, and the messages about orders waited for it."""
    began = time.process_time()
    read(words[:4_096], WORDS)
    assert time.process_time() - began < 2


@pytest.mark.parametrize(
    "words",
    [
        "AirPods Pro 2\nnew\nPrice 9,500 birr", "Oppo A58\nNew\nOppo warranty\n17,500 birr",
        "Galaxy Watch 6\nnew\nSM-R940\n21,000 birr",
    ],
)  # fmt: skip
def test_new_on_a_line_of_its_own_is_new(words: str) -> None:
    """The last check (D-212): the next line began with a Latin letter, and "new" was not read."""
    assert read(words, WORDS).condition == "new"
    assert read("New Maxi Dress\n2,500 birr", WORDS).condition is None


@pytest.mark.parametrize(
    "words", ["new price 12,000 birr", "New design\n12,000 birr", "new model\n12,000 birr"]
)
def test_a_new_price_is_no_new_thing(words: str) -> None:
    assert read(f"Wooden sofa\n{words}", WORDS).condition is None


def test_two_colours_alone_on_a_line_are_asked_about() -> None:
    """ "አረንጓዴ እና ቢጫ" (D-212): a dress in two colours, or one that has both. "ቀይ በነጭ" is one shirt."""
    for line in ("አረንጓዴ እና ቢጫ", "green and yellow", "ቀይና ነጭ"):
        said = read(f"የሴቶች ቀሚስ\n{line}\n1,800 ብር", WORDS)
        assert (said.comes_in, Ask.COLOURS in said.asks) == ((), True), line
    for line in ("ቀይ በነጭ", "A red and white dress", "#ጥቁር #ነጭ"):
        said = read(f"የሴቶች ቀሚስ\n{line}\n1,800 ብር", WORDS)
        assert (said.comes_in, Ask.COLOURS in said.asks) == ((), False), line
