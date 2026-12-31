"""The words of questions to a shop (D-172), in Telegram and by email.

What somebody wrote, and the product's name, are read when a message goes out and stand in no
table of messages: a question that staff took down, or that was answered since, is not sent."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from markx.core.brand import named

ASKED, ANSWERED, WAITS = "question.asked_for_seller", "question.answered", "question.waits"
TEMPLATES = frozenset({ASKED, ANSWERED, WAITS})
SHOP, PRODUCT, WORDS = "_shop", "_product", "_words"
ANSWER, PRIVATE = "_answer", "_only_for_me"
COUNT = "count"

TEXTS: dict[str, dict[str, tuple[str, ...]]] = named(
    {
        ASKED: {
            "en": ("A buyer asks {shop} about “{product}”:", "“{words}”"),
            "am": ("ለ«{shop}»፦ አንድ ገዢ ስለ «{product}» ይጠይቃሉ።", "«{words}»"),
        },
        ANSWERED: {
            "en": (
                "The shop answered your question about “{product}”.",
                "You: “{words}”",
                "The shop: “{answer}”",
            ),
            "am": (
                "ሱቁ ስለ «{product}» ለጠየቁት መልስ ሰጥቷል።",
                "እርስዎ፦ «{words}»",
                "ሱቁ፦ «{answer}»",
            ),
        },
        WAITS: {
            "en": (
                "The shop has not answered your question about “{product}” yet. [[brand]] sees that.",
                "You: “{words}”",
            ),
            "am": (
                "ሱቁ ስለ «{product}» ለጠየቁት ገና መልስ አልሰጠም። [[brand:am]] ይህን ያያል።",
                "እርስዎ፦ «{words}»",
            ),
        },
    }
)
HOW = {
    "en": "To answer, reply to this message here.",
    "am": "መልስ ለመስጠት፣ ለዚህ መልዕክት እዚሁ «Reply» በሚለው ይጻፉ።",
}
WHO_READS = {
    "en": "Your answer stands on the product's page for everybody. Write no phone number and no "
    "link in it.",
    "am": "መልስዎ በምርቱ ገጽ ላይ ለሁሉም ይታያል። ስልክ ቁጥርም ሆነ ሊንክ አይጻፉበት።",
}
ONLY_THEM = {
    "en": "Only the buyer reads your answer. Write no phone number and no link in it.",
    "am": "መልስዎን የሚያነቡት ገዢው ብቻ ናቸው። ስልክ ቁጥርም ሆነ ሊንክ አይጻፉበት።",
}
OTHERS = {
    "en": "The same product in other shops now: {count}.",
    "am": "ይኸው ምርት አሁን ያለባቸው ሌሎች ሱቆች፦ {count}።",
}
NO_OTHERS = {
    "en": "No other shop has the same product now.",
    "am": "ይኸው ምርት አሁን በሌላ ሱቅ የለም።",
}
SUBJECTS = {
    ASKED: {"en": "A buyer asks your shop", "am": "ገዢ ሱቅዎን ይጠይቃሉ"},
    ANSWERED: {"en": "The shop answered your question", "am": "ሱቁ ለጥያቄዎ መልስ ሰጥቷል"},
    WAITS: {
        "en": "The shop has not answered your question yet",
        "am": "ሱቁ ለጥያቄዎ ገና መልስ አልሰጠም",
    },
}
BUTTON = {
    ASKED: {"en": "Answer the question", "am": "ለጥያቄው መልስ ይስጡ"},
    ANSWERED: {"en": "Open the product", "am": "ምርቱን ክፈት"},
    WAITS: {"en": "See the product and its shops", "am": "ምርቱንና ሱቆቹን ይመልከቱ"},
}
_SPACES = re.compile(r"\s+")


class Missing(ValueError):
    """The question is not there to be told of."""


def lines(
    template: str, params: Mapping[str, Any], language: str, *, by_email: bool
) -> tuple[str, ...]:
    lang = "en" if language == "en" else "am"
    values: dict[str, str] = {}
    for name, key in (("shop", SHOP), ("product", PRODUCT), ("words", WORDS), ("answer", ANSWER)):
        values[name] = _SPACES.sub(" ", str(params.get(key) or "")).strip()
    needed = {"shop", "product", "words"} | ({"answer"} if template == ANSWERED else set())
    if not all(values[name] for name in needed):
        raise Missing(template)
    # Filled in one pass, so that nothing somebody wrote is read as one of these names.
    said = [_fill(line, values) for line in TEXTS[template][lang]]
    if template == ASKED:
        if not by_email:
            said.append(HOW[lang])
        said.append((ONLY_THEM if params.get(PRIVATE) else WHO_READS)[lang])
    if template == WAITS:
        count = int(params.get(COUNT) or 0)
        said.append(_fill(OTHERS[lang], {"count": str(count)}) if count else NO_OTHERS[lang])
    return tuple(said)


def _fill(line: str, values: Mapping[str, str]) -> str:
    return re.sub(r"\{(\w+)\}", lambda name: values[name[1]], line)
