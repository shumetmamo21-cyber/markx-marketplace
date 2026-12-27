"""D-172: what is not taken in a question or an answer that everybody reads, and what is."""

from __future__ import annotations

import time

import pytest

from markx.core.public_words import leads_elsewhere


@pytest.mark.parametrize(
    "words",
    [
        "Call me on 0911 22 33 44", "በ 0911223344 ይደውሉልኝ", "ስልኬ ፱፩፩ ፪፪ ፫፫ ፬፬",
        "+251 (911) 22-33-44", "0 9 1 1 2 2 3 3 4 4", "write to me@example.com",
        "see myshop.com for the colours", "shop.example.et/phones", "www.example.org",
        "https://t.me/abebe_shop", "t.me/abebe_shop", "@abebe_shop has it cheaper",
        "Telegram: abebe_shop", "telegram username: abebe", "ቴሌግራም፦ አበበ ሱቅ", "WhatsApp: 11 22 33",
        "ቴሌግራሜ ስሙ፦ abebe",
        # As people say it, without a sign between (the review of D-172).
        "telegram abebe_shop", "my telegram is abebe_shop", "telegram - abebe_shop",
        "find me on telegram as abebe_shop", "ቴሌግራም abebe_shop", "is there more on telegram abebe_shop?",
        "ቴሌግራም ላይ abebe_shop ብለው ይፈልጉኝ", "insta: abebe_shop", "IG: abebe_shop", "fb: abebe shop",
        "linktr.ee/abebe", "t me/abebe", "telegram abebe123", "My telegram is abebeshop",
        "911 22 33 44", "0911-223344", "00251911223344", "011 551 22 33", "+44 20 7946 0958",
        "me @ example . com", "bit.ly/abc", "abebeshop.et", "amazon.com/abebe", "gmail.com",
    ],
)  # fmt: skip
def test_a_number_a_website_or_a_name_leads_elsewhere(words: str) -> None:
    assert leads_elsewhere(words), words


@pytest.mark.parametrize(
    "words",
    [
        "Is it the version with 8/256 GB and Android 14.1?", "Does Telegram work on this phone?",
        "ቴሌግራም በዚህ ስልክ ላይ ይሠራል?", "Do you have sizes 36, 37, 38, 39 and 40?",
        "Is 1,850,000 birr the last price?", "Which year: 2015, 2016 or 2017?",
        "Is it new, i.e. never opened?", "ዋስትናው 12 ወር ነው ወይስ 24?", "USB 3.0 or 2.0?",
        "Does it fit a 6.7 inch phone, e.g. the A16?", "Is WhatsApp already on it?",
        "ዋጋው 45,000 ብር ነው?", "Model SM-A165F/DS, right?", "The battery: 5000 mAh?",
    ],
)  # fmt: skip
def test_what_people_ask_about_goods_is_taken(words: str) -> None:
    assert not leads_elsewhere(words), words


def test_no_words_keep_the_server_busy() -> None:
    for sign in ("a", "1", "9 ", "a.", "@", "_a", "telegram ", "ቴሌግራም ", "a-", "0 ", "me @ "):
        begun = time.perf_counter()
        leads_elsewhere((sign * 600)[:600])
        assert time.perf_counter() - begun < 0.1, sign
