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
        "0911, 22 33 44", "0911,22,33,44", "0911\n223344", "0911\t223344", "0911\u201422\u201433\u201444",
        "0911:22:33:44", "0911፣22፣33፣44", "0911 + 22 33 44", "0911*22*33*44", "(0911) 22-33-44",
        "telegram: abebeshop?", "my telegram is abebeshop, ok?", "Telegram: abebeshop. Is it there?",
        "ቴሌግራሜ abebeshop ነው", "me @ example . com", "bit.ly/abc", "abebeshop.et", "amazon.com/abebe", "gmail.com",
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
        # What the review of D-172 found refused.
        "Can I use my gmail on it?", "Is it the Huawei phone without Google and Gmail?",
        "Is the screen 1920x1080@60Hz?", "4K@120Hz?", "i5-1135G7@2.4GHz?",
        "Lead of 0.3, 0.5, 0.7, 0.9 or 1.0 mm?", "For 70 80 90 100 110 kg?", "Tyres 700/1200/20?",
        "Part number 0445110183?", "How is the camera for TikTok: good or bad?",
        "Does this work with Instagram: yes or no?", "ቴሌግራም፦ ይሠራል?", "ፌስቡክ: ይሰራል?",
        "Is it real.Us or UK version?", "Hello.me I want a red one", "Is it china.co or original?",
        "Is it from Amazon.com?", "A Booking.com gift card?", "Netflix/Spotify.com subscription?",
        "Is telegram installed on it?", "Is it 45 000 or 46 000 birr?", "ISBN 978-99944-2-123-4?",
        "From 2019 to 2024, which year?", "Do you have 900 800 700 gram?",
        "Telegram: works fine.", "WhatsApp: yes, it works.", "Instagram - yes, it runs well.",
        "ቴሌግራም፦ ይሠራል።", "ዋትስአፕ፦ አዎ ይሠራል።", "It is the Olympus TG-6.", "It is the Insta-360 X3.",
        "Facebook-ready, no SIM lock.", "My telegram is not working on my old phone. I want one that works",
        "We open again on 07/01/2027 10:00", "from 09/11/2026 - 12/11/2026", "ከ07/01/2027 - 10/01/2027 ዝግ ነን",
        "It arrives 07.02.2027 12 o'clock", "sizes 9 10 11 12 13", "Ages 7 8 9 10 11 12 13",
        "Is it from jumia.com?", "A canva.com account?", "Is the Play.Store on it?", "0.9, 1.1 or 2.2 mm?",
        "It costs 12,500 birr, 09:00 to 18:30.", "IMEI 356938035643809?", "Size 42 or 43, 2 pairs?",
    ],
)  # fmt: skip
def test_what_people_ask_about_goods_is_taken(words: str) -> None:
    assert not leads_elsewhere(words), words


def test_no_words_keep_the_server_busy() -> None:
    for sign in ("a", "1", "9 ", "a.", "@", "_a", "telegram ", "ቴሌግራም ", "a-", "0 ", "me @ "):
        begun = time.perf_counter()
        leads_elsewhere((sign * 600)[:600])
        assert time.perf_counter() - begun < 0.1, sign
