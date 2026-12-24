"""A phone number or an address among somebody's words is found however it is written, and
a product is left alone (D-140, `core/reach.py`)."""

from __future__ import annotations

import pytest

from markx.core.reach import says_how_to_reach, without_reach


@pytest.mark.parametrize(
    "words",
    [
        "0911223344", "0911 22 33 44", "0911-22-33-44", "0911/22/33/44", "0911–22–33–44",
        "0911,22,33,44", "0911_22_33_44", "0911:22:33:44", "0911•22•33•44", "0911 - 22 - 33 - 44",
        "(0911) 22 33 44", "+251 911 223 344", "251911223344", "911 22 33 44", "0711223344",
        "011 551 22 33", "09\u200b11\u200d22 33 44",
        "٠٩١١٢٢٣٣٤٤", "०९११२२३३४४", "０９１１２２３３４４", "+፪፭፩ ፱፩፩ ፪፪ ፫፫ ፬፬", "፱፻፲፩ ፳፪ ፴፫ ፵፬", "0 9 1 1 2 2 3 3 4 4",
        "me@example.com", "me @ example.com", "me＠example.com", "@abebe_k", "t.me/abebe_k",
        "t . me/abebe", "https://example.com/me", "www.example.com", "wa.me/251911223344",
        "facebook.com/abebe", "+1 202 555 0147", "+44 20 7946 0958", "+46 8 123 456",
        "me (at) example.com", "name [at] gmail.com", "me  @  example.com", "abebe@",
        "0911__22__33__44", "abebe at gmail com", "abebe at yahoo.com", "00251 911 22 33 44",
        "9 1 1 2 2 3 3 4 4", "91 122 33 44",
    ],
)  # fmt: skip
def test_it_is_found_and_left_out(words: str) -> None:
    said = f"a white cot, {words} please"
    assert says_how_to_reach(said), words
    left = without_reach(said)
    assert "…" in left
    assert left.startswith("a white cot")
    assert left.endswith("please")
    assert not says_how_to_reach(left)
    for part in ("911", "abebe", "example", "22 33", "551", "202", "7946", "123", "gmail"):
        assert part not in left, (words, left)


@pytest.mark.parametrize(
    "words",
    [
        "Samsung A15 128GB 6GB", "25000 birr, 2019 model", "iPhone 15 128 256 512", "???", "",
        "Lego 10294 10295", "S23+ / S24+", "C++ book", "2.5 kW, 220 V, 50 Hz", "size 38-39-40-41",
        "Toyota 1NZ-FE 2005-2010", "ሰዓት", "60 x 120 x 75 cm", "5W-30 4L", "12.5", "a.m. to p.m.",
        "first line\nsecond  line", "Shoes 36, 37, 38, 39, 40, 41", "iPhone 7 128 256 512",
        "Corolla 2017 2018 2019", "Lego 75192 75331", "2 pcs @ 500 birr", "9780134685991",
        "sizes 7 8 9 10 11 12 13", "6901234567892", "S23+ 128 256 512", "5 @500",
    ],
)  # fmt: skip
def test_a_product_is_left_as_it_was_written(words: str) -> None:
    assert without_reach(words) == words
