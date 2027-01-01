"""D-210: what MarkX reads in a shop's own post.

`tests/data/posts.jsonl` holds 306 posts as shops here write them, of 47 shops that do not exist, more
than half of them in Amharic, with faults and traps. Somebody who did not know how MarkX reads wrote them,
and wrote beside each what a person reads in it. The first 192 were the measure while the reader was made.
The others came afterwards: D-210 says how many of them were right the first time.
"""

from __future__ import annotations

import json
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
    own = {shop: frame(texts) for shop, texts in of_shop.items()}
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
    clear = [(post, said) for post, said in reads if post["price_birr"] is not None]
    assert sum(said.price_santim is not None for _, said in clear) >= 0.84 * len(clear)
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
