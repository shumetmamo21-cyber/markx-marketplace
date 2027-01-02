"""D-215: what a shop sells by, in the same words everywhere."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from markx.catalog import units
from markx.posts.prices import Why
from markx.posts.units_read import read_price_and_unit

WEB = Path(__file__).resolve().parents[4] / "apps" / "web"


@pytest.mark.parametrize("language", ["en", "am"])
def test_the_website_says_them_as_the_messages_do(language: str) -> None:
    said = json.loads((WEB / f"messages/{language}.json").read_text(encoding="utf-8"))["units"]
    expected = {}
    for unit in units.Unit:
        one, several, price = units.WORDS[unit][language]
        expected |= {f"{unit}_one": one, f"{unit}_many": several}
        if unit is not units.Unit.PIECE:
            expected[f"{unit}_price"] = price
    assert said == expected


def test_a_piece_is_said_as_before_and_a_kilo_with_its_name() -> None:
    assert units.priced("ETB 900", "piece", "en") == "ETB 900"
    assert units.priced("ETB 900", "kilo", "en") == "ETB 900 a kilo"
    assert units.priced("900 ብር", "kilo", "am") == "በኪሎ 900 ብር"
    assert [units.times(n, "kilo", "en") for n in (1, 3)] == ["1 kilo", "3 kilos"]
    assert units.times(3, "piece", "en") == "3 ×"
    # Kilos and pieces are never added up.
    each = [(2, "piece"), (12, "kilo"), (3, "piece")]
    assert units.in_all(each, "en") == "5 pieces, 12 kilos"
    assert units.in_all(each, "am") == "5 ፍሬ፣ 12 ኪሎ"
    assert units.things(each) == 6


@pytest.mark.parametrize(
    ("words", "birr", "unit"),
    [
        ("1 ኪሎ 900 ብር", 900, "kilo"), ("ቡና በኪሎ 720 ብር", 720, "kilo"),
        ("Coffee 900 birr per kg", 900, "kilo"), ("Coffee 900 birr/kg", 900, "kilo"),
        ("900 ብር በኪሎ", 900, "kilo"), ("በኪሎ ዋጋ፦ 1,100 ብር", 1_100, "kilo"),
        ("ጨርቅ 1 ሜትር ➖ 650 ብር", 650, "metre"), ("450 birr a metre, curtain", 450, "metre"),
        ("ዘይት 1 ሊትር 420 ብር", 420, "litre"), ("Teff 1 quintal 12,000 birr", 12_000, "quintal"),
        ("ሲሚንቶ 1 ኩንታል ዋጋ 1,450 ብር", 1_450, "quintal"), ("አንዱ ጥንድ 2500 ብር ብቻ", 2_500, "pair"),
        # As before: a part of the town, a length, a weight that it lifts.
        ("የቲቪ ማስቀመጫ 1.80 ሜትር ዋጋ 9,800 ብር", 9_800, "piece"),
        ("Dumbbell 5 kg 2,500 birr", 2_500, "piece"),
        ("ቴርሞስ 1 ሊትር\nዋጋ 850 ብር", 850, "piece"),
        # What a thing weighs, how long it is, and what goes into it (the review of D-215).
        ("Dumbbell 1 kg 1,200 birr", 1_200, "piece"),
        ("Coffee grinder\nCapacity 1 kg\n4,500 birr", 4_500, "piece"),
        ("HDMI cable 1 metre 450 ETB", 450, "piece"),
        ("USB charger cable 1 meter 300 birr", 300, "piece"),
        ("Milk frother 1 liter 2,500 birr", 2_500, "piece"),
        ("Kitchen scale max 1 kg 900 birr", 900, "piece"),
        ("Curtain rod 1 metre 450 birr", 450, "piece"),
        ("Cloth hanger stand 1 metre 2500 birr", 2_500, "piece"),
        ("Milk pitcher 1 litre 950 birr", 950, "piece"),
        ("ምርጥ የይርጋጨፌ ቡና\n1 ኪሎ 900 ብር\nከ2:00 እስከ 12:00 ሰዓት", 900, "kilo"),
        ("Pure olive oil 1 litre 1,400 birr", 1_400, "litre"),
        # "For one kilo", "one litre": what goes into it (the third look).
        ("ሻይ ማንቆርቆሪያ ለ1 ሊትር 900 ብር", 900, "piece"),
        ("Kettle one litre 1,500 birr", 1_500, "piece"),
        ("Kettlebell one kilo 900 birr", 900, "piece"),
        ("Type C cord one metre 300 birr", 300, "piece"),
        ("Water bottle holds a litre 900 birr", 900, "piece"),
        ("Bag for rice 1 kg 50 birr", 50, "piece"),
        # A shop that is called after its goods sells other things too.
        ("Habesha Coffee\nCoffee tamper 1 kg 2,000 birr", 2_000, "piece"),
        ("Addis Paint\nSprayer 1 litre 700 birr", 700, "piece"),
        ("Kettle 900 birr\nA litre of water in 3 minutes", 900, "piece"),
        ("Habesha Coffee\nYirgacheffe coffee\n1 kg 900 birr", 900, "kilo"),
        ("ነጭ ጤፍ ለ1 ኪሎ 140 ብር", 140, "kilo"),
        ("ቡና 1 ኪሎ 900 ብር በነፃ እናደርሳለን", 900, "kilo"),
        ("Honey 850 birr a kilo", 850, "kilo"),
        ("ነጭ ጤፍ 1 ኩንታል 13,500 ብር", 13_500, "quintal"),
        # And said in so many words it holds for a cable too.
        ("Cable 300 birr per metre", 300, "metre"), ("የኤሌክትሪክ ሽቦ በሜትር 450 ብር", 450, "metre"),
    ],
)  # fmt: skip
def test_a_post_says_what_the_price_is_for(words: str, birr: int, unit: str) -> None:
    price, its = read_price_and_unit(words)
    assert (price.santim, its) == (birr * 100, unit)


@pytest.mark.parametrize(
    "words",
    [
        "25 ኪሎ ጆንያ 400 ብር", "ጠረጴዛ 1 ሜትር 5,000 ብር", "ጥሬ በኪሎ 720 ብር\nየተቆላ በኪሎ 980 ብር",
        "1 pair 150 birr\n6 pairs 750 birr", "የሩዝ ማብሰያ ለ1 ኪሎ 3,500 ብር", "ቶሞካ ቡና\nየኬክ ፎርም 1 ኪሎ 1,500 ብር",
        "ሰላም ጨርቅ\nየመጋረጃ ዘንግ\n1 ሜትር 450 ብር", "የቻርጅ ገመድ በ1 ሜትር 250 ብር", "ማር 1.5/ኪሎ 450 ብር", "የኬክ ፎርም ለ1 ኪሎ 1,500 ብር", "የቻርጅ ገመድ የ1 ሜትር 250 ብር",
        "ጋሪ 1 ኩንታል 6,000 ብር", "Hand trolley 1 quintal 6,000 birr",
        "የቻርጀር ኬብል 1 ሜትር 250 ብር", "የቻርጅ ገመድ\n1 ሜትር 250 ብር", "ታይፕ ሲ ገመድ 1 ሜትር 300 ብር",
        "ሻይ ማንቆርቆሪያ 1 ኪሎ 900 ብር", "የብረት ዱምቤል 1 ኪሎ 800 ብር", "የጨርቅ ማድረቂያ 1 ሜትር 2,500 ብር", "ለኬክ መጋገሪያ 1 ኪሎ 1,500 ብር", "አራት ኪሎ 900 ብር", "1 ሊትር 850 ብር\n1.9 ሊትር 1,250 ብር",
    ],
)  # fmt: skip
def test_what_can_mean_two_things_is_asked_about_as_before(words: str) -> None:
    price, unit = read_price_and_unit(words)
    assert price.santim is None
    assert price.why in (Why.SEVERAL, Why.UNCLEAR)
    assert unit == "piece"
