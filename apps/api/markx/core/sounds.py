"""Amharic in small Latin letters, by its sound (D-192): ሰላም ሞባይል becomes "selam mobayl".

Only for the link of a shop. The search keeps its own way (`core.ethiopic`), which throws the vowels
away. Each Ethiopic letter is a consonant with its vowel, and Unicode's own name of the letter says
both: "ETHIOPIC SYLLABLE MO". The sixth form has no vowel of its own; a short "i" is spoken in it
wherever consonants would otherwise stand together that nobody can say: ክብር is "kibir", መንግሥት
"mengist", መስፍን "mesfin", አንድነት "andinet".
"""

from __future__ import annotations

import re
import unicodedata

# Unicode's names of the consonants, where its spelling is not how people write the sound. In capital
# letters those that are spoken with a stop in the throat (ቀ, ጠ, ጰ): no borrowed word begins with one
# and another consonant. They are written small at the end like all others.
_CONSONANTS = {
    "HH": "h", "SZ": "s", "X": "h", "KX": "h", "GLOTTAL": "", "PHARYNGEAL": "", "Q": "K",
    "QH": "K", "C": "ch", "TZ": "ts", "DD": "d", "GG": "ng", "SS": "s", "SHSH": "sh", "TTH": "T",
    "CC": "ch", "CCH": "ch", "CCHH": "ch", "CHH": "ch", "ZZ": "z", "ZZH": "zh", "TH": "T", "PH": "P",
}  # fmt: skip
# እ and ዕ: a vowel at the beginning of a word, and inside it only a stop between two sounds.
_STOP = "'"
_VOWELS = {"A": "e", "U": "u", "I": "i", "AA": "a", "EE": "e", "E": "", "O": "o", "OA": "o"}
# The first form of these is spoken like the fourth.
_OPEN = {"H", "HH", "X", "GLOTTAL", "PHARYNGEAL"}
_CARRIERS = {"GLOTTAL", "PHARYNGEAL"}  # አ and ዐ: a vowel alone
# With a rounded sound these have their own five letters (ቈ, ቋ …), and the others only one: ሏ.
_ROUNDED_ROWS = {"Q", "QH", "K", "KX", "G", "GG"}
_LETTER = re.compile(r"ETHIOPIC SYLLABLE (?:SEBATBEIT )?(\S*?) ?(W?)(AA|EE|OA|A|U|I|E|O)")
# Two consonants that begin a borrowed word together, or a part of one: ፕላዛ plaza, ስቶር stor.
_BEGIN_TOGETHER = re.compile(r"(?:[bfgkp][rl]|tr|s[tpk])")
# Two that end a word together: ስልክ silk, ሞባይል mobayl, ልብስ libs. Between any others stands an "i".
_END_TOGETHER = re.compile(
    r"[yw].+|r(?!n$|l$|r$|h$).+|[lmnf](?:[tdkgbpj]|ch|ts|s|sh)|(?:s|sh)[tkp]|[kptb]s"
)

_Sound = tuple[str, str]  # a consonant, which may be none, and its vowel, which may be none


def _of_letter(char: str) -> _Sound | None:
    named = _LETTER.fullmatch(unicodedata.name(char, ""))
    if named is None:
        return None
    consonant, rounded, vowel = named.groups()
    if not consonant:
        consonant, rounded = "W", ""  # ወ itself
    spoken = _VOWELS[vowel]
    if vowel == "A" and (consonant in _OPEN or (rounded and consonant not in _ROUNDED_ROWS)):
        spoken = "a"
    elif vowel == "E" and consonant in _CARRIERS:
        spoken = _STOP
    return _CONSONANTS.get(consonant, consonant.lower()) + ("w" if rounded else ""), spoken


def _word(sounds: list[_Sound]) -> str:
    """A word of Ethiopic letters. `run`: consonants that wait, because no vowel follows them."""
    said, run = "", list[str]()
    for consonant, vowel in sounds:
        if vowel == _STOP:
            if said or run:
                continue
            vowel = "e"
        if not vowel:
            run.append(consonant)
            continue
        said += _joined(run, begins=not said, before=consonant) + consonant + vowel
        run = []
    return (said + _joined(run, begins=not said, before=None)).lower()


def _joined(run: list[str], *, begins: bool, before: str | None) -> str:
    """The consonants of `run` with an "i" where one is spoken. `begins`: no vowel came before them.
    `before`: the consonant that follows with a vowel of its own; None at the end of a word."""
    if not run:
        return ""
    if begins and not (len(run) == 1 and before and _BEGIN_TOGETHER.match(run[0] + before)):
        return run[0] + "i" + _joined(run[1:], begins=False, before=before)
    if before is None:
        # What ends the word, one consonant or two; whoever stands before that needs an "i", the one
        # before closes the syllable before, and so on.
        ends = 2 if len(run) > 1 and _END_TOGETHER.fullmatch("".join(run[-2:]).lower()) else 1
        head = run[:-ends]
        return "".join(
            one + ("i" if (len(head) - at) % 2 else "") for at, one in enumerate(head)
        ) + "".join(run[-ends:])  # fmt: skip
    after = [*run[1:], before]
    return "".join(
        one + ("i" if at % 2 and not _BEGIN_TOGETHER.match(one + after[at]) else "")
        for at, one in enumerate(run)
    )


def _number(digits: str) -> str:
    """፳፬ is 24, ፻፳ is 120, ፲፱፻፺፱ is 1999."""
    total = part = 0
    for digit in digits:
        worth = int(unicodedata.numeric(digit))
        if worth == 10_000:
            total, part = (total + part or 1) * worth, 0
        elif worth == 100:
            total, part = total + (part or 1) * worth, 0
        else:
            part += worth
    return str(total + part)


def in_latin_letters(text: str) -> str:
    """The text with every Ethiopic letter written by its sound; the rest stays as it is."""
    said: list[str] = []
    sounds: list[_Sound] = []
    digits = ""
    for char in unicodedata.normalize("NFC", text) + "\n":
        name = unicodedata.name(char, "")
        if name.startswith("ETHIOPIC COMBINING"):
            continue  # how long a sound is
        sound = _of_letter(char)
        counts = name.startswith(("ETHIOPIC DIGIT", "ETHIOPIC NUMBER"))
        if sounds and sound is None:
            said.append(_word(sounds))
            sounds = []
        if digits and not counts:
            said.append(_number(digits))
            digits = ""
        if sound is not None:
            sounds.append(sound)
        elif counts:
            digits += char
        else:
            # ፡ and ። stand between words, also without a space.
            said.append(" " if "\u1360" <= char <= "\u1368" else char)
    return "".join(said[:-1])
