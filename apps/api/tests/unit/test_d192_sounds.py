"""An Amharic name in small Latin letters, by its sound (D-192, 2)."""

from __future__ import annotations

import re
import unicodedata

import pytest

from markx.core.slugs import slug_by_sound, slugify
from markx.core.sounds import in_latin_letters


@pytest.mark.parametrize(
    ("name", "link"),
    [
        ("ሰላም ሞባይል", "selam-mobayl"),  # the founder's own example
        ("Selam ሞባይል", "selam-mobayl"),
        ("አዲስ Electronics 2", "adis-electronics-2"),
        ("መርካቶ ስልክ ቤት", "merkato-silk-bet"),
        # A short "i" is spoken where consonants stand together.
        ("ብርሃን", "birhan"), ("ክብር", "kibir"), ("ንግድ", "nigid"), ("ልብስ", "libs"), ("መንግሥት", "mengist"), ("መንግሥቱ", "mengistu"),
        ("አንድነት", "andinet"), ("ትምህርት", "timhirt"), ("ትዕግስት", "tigist"), ("ክፍሌ", "kifle"),
        ("ድሬዳዋ", "diredawa"), ("ልደታ", "lideta"),
        ("መስፍን", "mesfin"), ("መድኅን", "medhin"), ("ድንግል", "dingil"), ("ወንድም", "wendim"),
        ("ድልድይ", "dildiy"), ("ጥቅምት", "tikimt"), ("ሰምንት", "semint"), ("ፋሽን", "fashin"),
        # ኤ inside a word is a vowel; እ and ዕ there are none. ወ is spoken like the others.
        ("ዳንኤል", "danel"), ("ገብርኤል", "gebriel"), ("ሚካኤል ሞባይል", "mikael-mobayl"),
        ("ሳሙኤል", "samuel"), ("እስራኤል", "esrael"), ("ናትናኤል", "natnael"), ("አማኑኤል", "amanuel"),
        ("ወርቅ", "werk"), ("ወሎ", "welo"), ("ወጣት", "wetat"), ("መለዋወጫ", "melewawecha"),
        # What is spoken with a stop in the throat begins no word together with another.
        ("ጥላሁን", "tilahun"), ("ጥራት", "tirat"), ("ስጦታ", "sitota"), ("ቅሬታ", "kireta"),
        ("ሥላሴ", "silase"), ("ኮንስትራክሽን", "konstrakshin"), ("ትራንስፖርት", "transport"),
        # Borrowed words keep the two consonants that they begin with.
        ("ፕላዛ", "plaza"), ("ስቶር", "stor"), ("ግሩፕ", "grup"), ("ኤሌክትሮኒክስ", "elektroniks"),
        # ጠ and ጰ are written as they are spoken, ጸ and ፀ alike, and letters of one sound alike.
        ("ጥበብ", "tibeb"), ("ኢትዮጵያ", "ityopya"), ("ፀሐይ", "tsehay"), ("ጸሀይ", "tsehay"),
        ("ሐዋሳ", "hawasa"), ("ሃዋሳ", "hawasa"), ("ዓለም", "alem"), ("ኣለም", "alem"),
        ("ኳስ", "kwas"), ("ሟቋ", "mwakwa"), ("የእናት ጓዳ", "yenat-gwada"),
        ("ሱቅ ፳፬", "suk-24"), ("፲፱፻፺፱", "1999"), ("፪፼፫፻", "20300"),
        ("ሰላም፡ሞባይል።", "selam-mobayl"), ("«ሰላም» ሞባይል", "selam-mobayl"),
        ("Café Abebe's", "cafe-abebe-s"),
    ],
)  # fmt: skip
def test_a_name_is_written_by_its_sound(name: str, link: str) -> None:
    assert slug_by_sound(name) == link


def test_latin_names_are_what_they_were() -> None:
    for name in ("Merkato Phones PLC", "A & B – 24/7", "  Selam   Mobile ", "Tecno®", "x" * 90):
        assert slug_by_sound(name) == slugify(name)


def test_every_ethiopic_letter_has_a_sound_in_small_latin_letters() -> None:
    blocks = [(0x1200, 0x1380), (0x1380, 0x1390), (0x2D80, 0x2DE0), (0xAB00, 0xAB30)]
    letters = [
        chr(code)
        for begin, end in blocks
        for code in range(begin, end)
        if unicodedata.category(chr(code)) == "Lo"
    ]
    assert len(letters) > 450
    for letter in letters:
        said = in_latin_letters(letter)
        assert re.fullmatch("[a-z]{1,4}", said), (letter, said)
