"""Where every Amharic text of MarkX stands in this repository (D-157).

Read by two tools: `scripts.amharic_texts`, which writes the list that somebody reads, and
`scripts.take_amharic`, which puts a taken correction back where the text stands.

* `apps/web/messages/am.json`, beside `en.json`: the pages, the messages in MarkX, the refusals;
* the modules of `markx` that write to Telegram, by email and by SMS, the bot's own words, the
  notice at checkout and the settings' descriptions. Each text is found by the code's own
  shape: the English stands in the same place of the same dictionary, or of the other
  branch. A text whose English is not found is a fault, said by `texts_of_code`: write it in
  one of the shapes that the others have;
* the few words that stand in the web app's own code;
* the words that the search knows (`markx/search/words.tsv`, D-169): one text for each meaning,
  with every Amharic word for it.

Not here, on purpose: the four rule texts (the founder and the lawyer write them), what only
whoever runs the server sees (`ARCHITECT`), and lists of words that are compared and never
shown (`COMPARED`). The names of the categories stand in the database (`markx.amharic`).
"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

API = Path(__file__).resolve().parent.parent
WEB = API.parent / "web"
MESSAGES_AM = WEB / "messages" / "am.json"
MESSAGES_EN = WEB / "messages" / "en.json"

LETTER = re.compile("[\u1200-\u135a]")

# Read by whoever runs the server, never by a buyer, a shop or staff.
ARCHITECT = {
    "markx/backup/__main__.py", "markx/backup/config.py", "markx/core/config.py",
    "markx/ops/telegram_setup.py",
}  # fmt: skip
# Words that something is compared with.
COMPARED = {
    "markx/rules/service.py", "markx/sellers/names.py", "markx/search/words.py",
    "markx/search/matching.py", "markx/core/public_words.py", "markx/core/brand.py",
    "markx/core/setting_words.py", "markx/posts/prices.py", "markx/posts/units_read.py", "markx/posts/reading.py",
}  # fmt: skip
# In the web app: the marks of a gap in a rule (compared), and the forms for one ("1 ቀን"),
# which follow the texts of the guide and change with them, by hand. And the name alone, which
# `brand/make.py` writes (D-196).
WEB_COMPARED = {"src/lib/rule-text.ts", "src/lib/guide.ts", "src/lib/called.ts"}

# Where a module's texts are met: a key of `reading.at` in the messages.
MET = {
    "markx/accounts/invitations.py": "bot",
    "markx/accounts/service.py": "sms",
    "markx/accounts/telegram_codes.py": "bot",
    "markx/accounts/telegram_link.py": "bot",
    "markx/accounts/telegram_sign_in.py": "bot",
    "markx/core/ethiopian.py": "dates",
    "markx/core/money.py": "prices",
    "markx/core/settings_am.py": "settings",
    "markx/notifications/email_texts.py": "email",
    "markx/notifications/order_email_texts.py": "email",
    "markx/delivery/places_desk.py": "places",
    "markx/kept/texts.py": "email",
    "markx/phones/news.py": "phone",
    "markx/notifications/post_texts.py": "telegram",
    "markx/notifications/question_texts.py": "telegram",
    "markx/notifications/shop_texts.py": "telegram",
    "markx/notifications/application_texts.py": "email",
    "markx/notifications/staff_texts.py": "staffMessage",
    "markx/notifications/step_texts.py": "telegram",
    "markx/notifications/texts.py": "telegram",
    "markx/orders/limits.py": "checkoutRefusal",
    "markx/orders/crowd.py": "checkoutRefusal",
    "markx/saying_no/refusals.py": "checkoutRefusal",
    "markx/catalog/choices.py": "choice",
    "markx/catalog/units.py": "prices",
    "markx/orders/number.py": "bot",
    "markx/orders/notice.py": "notice",
    "markx/telegram_bot/texts.py": "bot",
}
_MONTHS = (
    "Meskerem", "Tikimt", "Hidar", "Tahsas", "Tir", "Yekatit", "Megabit", "Miyazya", "Ginbot",
    "Sene", "Hamle", "Nehase", "Pagume",
)  # fmt: skip
_GREGORIAN_MONTHS = (
    "January", "February", "March", "April", "May", "June", "July", "August", "September",
    "October", "November", "December",
)  # fmt: skip
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_PARTS_OF_THE_DAY = (
    "(time) at night", "(time) in the morning", "(time) in the afternoon", "(time) in the evening",
)  # fmt: skip


# What each list of words in `core/ethiopian.py` says, in its order.
_CALENDAR = {
    "MONTHS_AM": tuple(f"{one} (a month)" for one in _MONTHS),
    "DAY_PARTS": _PARTS_OF_THE_DAY,
    "GREGORIAN_AM": tuple(f"{one} (a month, shortened)" for one in _GREGORIAN_MONTHS),
    "WEEKDAYS_AM": tuple(f"{one} (a day of the week)" for one in _WEEKDAYS),
}


# In the web app's own code: the English of a file's texts, one after the other.
WEB_WORDS: dict[str, tuple[str, ...]] = {
    "src/lib/ethiopian.ts": (
        *(f"{month} (a month)" for month in _MONTHS),
        # Each as it stands alone, and as it is said behind "from" and "until" (D-200).
        *(words for part in _PARTS_OF_THE_DAY for words in (part, f"{part}, behind from and until")),
        *(f"{day} (a day of the week)" for day in _WEEKDAYS),
    ),
    "src/lib/format.ts": ("this minute",),
    "src/lib/price.ts": ("ETB {digits}",),
}  # fmt: skip
WEB_MET = {
    "src/lib/ethiopian.ts": "dates", "src/lib/format.ts": "dates", "src/lib/price.ts": "prices",
    "src/lib/fallback-text.ts": "errors",
}  # fmt: skip


class Unclear(ValueError):
    """An Amharic text whose place or English cannot be told."""


@dataclass(frozen=True, slots=True)
class Found:
    """One text in one place. `am` is as somebody reads it, without the spaces around it."""

    am: str
    en: str
    file: Path
    # A key of the messages ("cart.title"), or the module and the line.
    place: str
    met: str
    key: tuple[str, ...] = ()  # of a JSON file
    span: tuple[int, int] = (0, 0)  # of a file of code, in characters
    # What is written for each `{name}` in a file of code.
    names: tuple[tuple[str, str], ...] = ()
    # The code of a meaning in the search's words.
    word: str | None = None
    # The spaces around it, which a reader does not see: " እና " between two names.
    around: tuple[str, str] = ("", "")


def _around(text: str) -> tuple[str, str]:
    return text[: len(text) - len(text.lstrip())], text[len(text.rstrip()) :]


def is_amharic(text: str) -> bool:
    return LETTER.search(text) is not None


def _in_english(text: str) -> bool:
    """There are words in it, and none is Amharic."""
    return not is_amharic(text) and re.search("[A-Za-z]", re.sub(r"\{\w+\}", "", text)) is not None


# -- the messages of the web app -----------------------------------------------------------


def leaves(tree: Any, at: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], str]]:
    if isinstance(tree, dict):
        for key, value in tree.items():
            yield from leaves(value, (*at, key))
    elif isinstance(tree, str):
        yield at, tree
    else:
        raise Unclear(f"messages: {'.'.join(at)} is no text")


# On the English pages as on the Amharic ones the language's name stands in its own letters.
_THE_LANGUAGE = "Amharic (the name of the language)"


def texts_of_messages() -> list[Found]:
    english = dict(leaves(json.loads(MESSAGES_EN.read_text(encoding="utf-8"))))
    return [
        Found(
            am.strip(), _THE_LANGUAGE if is_amharic(english[key]) else english[key].strip(), MESSAGES_AM, ".".join(key), "",
            key=key, around=_around(am),
        )
        for key, am in leaves(json.loads(MESSAGES_AM.read_text(encoding="utf-8")))
        if is_amharic(am)
    ]  # fmt: skip


# -- the modules of the API ----------------------------------------------------------------

_Step = tuple[str, Any]


class _Module:
    def __init__(self, file: Path) -> None:
        self.file = file
        self.text = file.read_text(encoding="utf-8")
        self.tree = ast.parse(self.text)
        self.up: dict[ast.AST, ast.AST] = {}
        for node in ast.walk(self.tree):
            for child in ast.iter_child_nodes(node):
                self.up[child] = node
        self._starts = [0]
        for line in self.text.split("\n"):
            self._starts.append(self._starts[-1] + len(line) + 1)
        self._lines = self.text.split("\n")

    def span(self, node: ast.expr) -> tuple[int, int]:
        """In characters: Python counts the columns of a line in bytes."""

        def at(line: int, column: int) -> int:
            before = self._lines[line - 1].encode()[:column].decode()
            return self._starts[line - 1] + len(before)

        assert node.end_lineno is not None
        assert node.end_col_offset is not None
        return at(node.lineno, node.col_offset), at(node.end_lineno, node.end_col_offset)


def _name_of(node: ast.expr) -> str:
    """What stands between the brackets of an f-string, as a word."""
    if isinstance(node, ast.Subscript):
        return _name_of(node.value)
    if isinstance(node, ast.Attribute):
        return node.attr.lower()
    if isinstance(node, ast.Name):
        return node.id.lower()
    raise Unclear(f"{ast.unparse(node)} in an f-string: give it a name first")


# The name of the marketplace in an f-string, as the mark that stands for it elsewhere (D-196).
_BRAND_IN_CODE = {
    "brand": "[[brand]]", "brand_am": "[[brand:am]]",
    "a_brand": "[[a brand]]", "a_brand_first": "[[A brand]]",
}  # fmt: skip


def _said(node: ast.AST | None) -> tuple[str, tuple[tuple[str, str], ...]] | None:
    """A string as it is read, `{name}` for what is filled in; None for anything else."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value, ()
    if not isinstance(node, ast.JoinedStr):
        return None
    out, names = "", {}
    for part in node.values:
        if isinstance(part, ast.Constant):
            out += str(part.value)
            continue
        assert isinstance(part, ast.FormattedValue)
        if isinstance(part.value, ast.IfExp):  # the "s" of "hours", in English only
            out += f"({ast.literal_eval(part.value.body) or ast.literal_eval(part.value.orelse)})"
            continue
        name = _name_of(part.value)
        if name in _BRAND_IN_CODE:
            out += _BRAND_IN_CODE[name]
            continue
        names[name] = ast.unparse(part).removeprefix("f").strip("\"'")
        out += f"{{{name}}}"
    return out, tuple(names.items())


def _step(parent: ast.AST, child: ast.AST) -> _Step:
    if isinstance(parent, ast.Dict):
        for key, value in zip(parent.keys, parent.values, strict=True):
            if value is child:
                return ("key", ast.unparse(key) if key else None)
    if isinstance(parent, ast.keyword):
        return ("field", "value")
    if isinstance(parent, ast.Call) and isinstance(child, ast.keyword):
        return ("keyword", child.arg)
    for name, value in ast.iter_fields(parent):
        if value is child:
            return ("field", name)
        if isinstance(value, list) and child in value:
            return (name, value.index(child))
    raise Unclear("a text at no place of its parent")


def _follow(node: ast.AST | None, steps: list[_Step]) -> ast.AST | None:
    """The same place in another part of the code."""
    for what, where in steps:
        if node is None:
            return None
        if what == "key":
            if not isinstance(node, ast.Dict):
                return None
            node = next(
                (v for k, v in zip(node.keys, node.values, strict=True)
                 if (ast.unparse(k) if k else None) == where), None,
            )  # fmt: skip
        elif what == "keyword":
            if not isinstance(node, ast.Call):
                return None
            node = next((one for one in node.keywords if one.arg == where), None)
        elif what == "field":
            node = getattr(node, where, None)
        else:
            several = getattr(node, what, None)
            if not isinstance(several, list) or where >= len(several):
                return None
            node = several[where]
    return node


def _language_of(test: ast.expr) -> str | None:
    """ "am" for `language == "am"`, "en" for the other."""
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq):
        right = test.comparators[0]
        if isinstance(right, ast.Constant) and right.value in ("am", "en"):
            return str(right.value)
    return None


def _statement_like(
    statements: list[ast.stmt], like: ast.stmt, steps: list[_Step]
) -> ast.AST | None:
    """The other language's `return`, or its value for the same name."""
    for one in statements:
        if type(one) is not type(like):
            continue
        if (
            isinstance(like, ast.Assign)
            and isinstance(one, ast.Assign)
            and (ast.unparse(like.targets[0]) != ast.unparse(one.targets[0]))
        ):
            continue
        found = _follow(one, steps)
        if _said(found) is not None:
            return found
    return None


def _english_of(module: _Module, node: ast.expr) -> ast.AST | None:
    steps: list[_Step] = []
    child: ast.AST = node
    while child in module.up:
        parent = module.up[child]
        found: ast.AST | None = None
        if isinstance(parent, ast.Dict):
            keys = [k.value if isinstance(k, ast.Constant) else None for k in parent.keys]
            if "am" in keys and "en" in keys and parent.values[keys.index("am")] is child:
                found = _follow(parent.values[keys.index("en")], steps)
        elif isinstance(parent, ast.keyword) and parent.arg == "am":
            call = module.up[parent]
            if isinstance(call, ast.Call):
                other = next((one for one in call.keywords if one.arg == "en"), None)
                found = _follow(other.value if other else None, steps)
        elif isinstance(parent, ast.IfExp) and (language := _language_of(parent.test)):
            here = parent.body if language == "am" else parent.orelse
            if child is here:
                found = _follow(parent.orelse if here is parent.body else parent.body, steps)
        elif isinstance(parent, ast.Tuple) and len(parent.elts) == 2 and parent.elts[0] is child:
            # (Amharic, English). Two lines of one Amharic message are no such pair, also when the
            # second is only a gap in quotation marks: «{words}».
            other_said = _said(_follow(parent.elts[1], steps))
            if other_said is not None and _in_english(other_said[0]):
                found = _follow(parent.elts[1], steps)
        elif isinstance(parent, ast.If) and isinstance(child, ast.stmt):
            if _language_of(parent.test) == "am" and child in parent.body:
                body = _body_around(module, parent)
                after = body[body.index(parent) + 1 :]
                found = _statement_like(parent.orelse or after, child, steps)
        elif isinstance(parent, ast.FunctionDef) and isinstance(child, ast.stmt):
            for before in parent.body[: parent.body.index(child)]:
                if isinstance(before, ast.If) and _language_of(before.test) == "en":
                    found = _statement_like(before.body, child, steps)
        if found is not None and _said(found) is not None:
            return found
        steps.insert(0, _step(parent, child))
        child = parent
    return None


def _body_around(module: _Module, node: ast.stmt) -> list[ast.stmt]:
    parent = module.up[node]
    for _, value in ast.iter_fields(parent):
        if isinstance(value, list) and node in value:
            return value
    raise Unclear("a statement outside every body")


def _descriptions() -> dict[str, str]:
    """The English of `settings_am.py` stands beside each setting."""
    from markx.core import settings_store

    return {spec.key: spec.description for spec in settings_store._WRITTEN}


def _of_module(relative: str) -> list[Found]:
    module = _Module(API / relative)
    docs = {
        id(node.body[0].value)
        for node in ast.walk(module.tree)
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef)
        and node.body
        and isinstance(node.body[0], ast.Expr)
    }
    out: list[Found] = []
    for node in ast.walk(module.tree):
        if not isinstance(node, ast.Constant | ast.JoinedStr) or id(node) in docs:
            continue
        if isinstance(module.up.get(node), ast.JoinedStr | ast.FormattedValue):
            continue
        said = _said(node) if _has_letters(node) else None
        if said is None:
            continue
        where = f"{relative}:{node.lineno}"
        if relative == "markx/core/settings_am.py":
            holder = module.up[node]
            assert isinstance(holder, ast.Dict)
            key = holder.keys[holder.values.index(node)]
            assert isinstance(key, ast.Constant)
            english = _descriptions()[str(key.value)]
        elif relative == "markx/core/ethiopian.py":
            holder = module.up[node]
            assert isinstance(holder, ast.Tuple)
            assert isinstance(holder, ast.Tuple)
            one: ast.expr = node
            if not isinstance(module.up[holder], ast.Assign):  # beside the hour it begins at
                one, holder = holder, module.up[holder]
            named = module.up[holder]
            assert isinstance(holder, ast.Tuple)
            assert isinstance(named, ast.Assign)
            assert isinstance(named.targets[0], ast.Name)
            english = _CALENDAR[named.targets[0].id][holder.elts.index(one)]
        else:
            other = _said(_english_of(module, node))
            if other is None:
                raise Unclear(f"{where}: no English is found for this text: {said[0][:60]}")
            english = other[0]
        met = MET.get(relative)
        if met is None:
            raise Unclear(f"{relative} has Amharic: say in MET where it is met, or why not")
        out.append(
            Found(said[0].strip(), english.strip(), module.file, where, met,
                  span=module.span(node), names=said[1], around=_around(said[0]))
        )  # fmt: skip
    return out


def _has_letters(node: ast.Constant | ast.JoinedStr) -> bool:
    parts = node.values if isinstance(node, ast.JoinedStr) else [node]
    return any(
        isinstance(one, ast.Constant) and isinstance(one.value, str) and is_amharic(one.value)
        for one in parts
    )


def texts_of_code() -> list[Found]:
    out: list[Found] = []
    for file in sorted((API / "markx").rglob("*.py")):
        relative = file.relative_to(API).as_posix()
        if relative in ARCHITECT | COMPARED or not is_amharic(file.read_text(encoding="utf-8")):
            continue
        out += _of_module(relative)
    # In the order in which `MET` names them, each module from its top.
    order = list(MET)
    return sorted(out, key=lambda one: order.index(one.place.rsplit(":", 1)[0]))


# -- the web app's own code ----------------------------------------------------------------

_STRING = re.compile(r'"(?:[^"\\\n]|\\.)*"|`[^`]*`')
_COMMENT = re.compile(r"/\*.*?\*/|(?<![:\"'])//[^\n]*", re.S)
_FALLBACK = "src/lib/fallback-text.ts"


def texts_of_web_code() -> list[Found]:
    out: list[Found] = []
    for file in sorted((WEB / "src").rglob("*.ts*")):
        relative = file.relative_to(WEB).as_posix()
        if ".test." in file.name or relative in WEB_COMPARED:
            continue
        text = file.read_text(encoding="utf-8")
        # The comments' letters are nobody's text; the places of the others stay.
        code = _COMMENT.sub(lambda comment: " " * len(comment.group()), text)
        found = [match for match in _STRING.finditer(code) if is_amharic(match.group())]
        if not found:
            continue
        if relative == _FALLBACK:
            english = [_other_language(relative, code, match) for match in found]
        else:
            english = list(WEB_WORDS.get(relative, ()))
        if len(english) != len(found):
            raise Unclear(
                f"{relative}: Amharic in the code of the web app. Put it into the messages, or "
                "name its English in WEB_WORDS"
            )
        for match, en in zip(found, english, strict=True):
            written = match.group()
            for name, mark in _BRAND_IN_CODE.items():
                written = written.replace(f"${{{name.upper()}}}", mark)
            am = re.sub(r"\$\{(\w+)\}", r"{\1}", written[1:-1])
            if "\\" in am:
                raise Unclear(f"{relative}: {am[:40]} is written with a backslash")
            names = tuple((n, f"${{{n}}}") for n in re.findall(r"\$\{(\w+)\}", written))
            place = f"{relative}:{code.count(chr(10), 0, match.start()) + 1}"
            out.append(
                Found(am, en, file, place, WEB_MET[relative], span=match.span(), names=names)
            )
    for key, value in leaves(json.loads(MESSAGES_EN.read_text(encoding="utf-8"))):
        if is_amharic(value):
            place = f"en:{'.'.join(key)}"
            out.append(
                Found(value, _THE_LANGUAGE, MESSAGES_EN, place, "language",
                      key=key)
            )  # fmt: skip
    return out


def _other_language(relative: str, code: str, match: re.Match[str]) -> str:
    key = re.search(r"(\w+):\s*$", code[: match.start()])
    other = (
        re.search(rf"\b{key.group(1)}: [\"`]([^\"`]+)[\"`]", code[code.index("  en: {") :])
        if key
        else None
    )
    if other is None:
        raise Unclear(f"{relative}: no English is found for {match.group()[:60]}")
    return other.group(1).replace("${BRAND}", "[[brand]]")


# -- the words that the search knows ---------------------------------------------------------

WORDS_FILE = "markx/search/words.tsv"
AMHARIC_COLUMN = 5


def texts_of_words() -> list[Found]:
    file = API / WORDS_FILE
    out = []
    for line in file.read_text(encoding="utf-8").splitlines()[1:]:
        _, code, _, _, english, amharic, latin = line.split("\t")
        if is_amharic(amharic):
            out.append(Found(amharic, english or latin, file, f"words:{code}", "words", word=code))
    return out


def every_text() -> list[Found]:
    return texts_of_messages() + texts_of_code() + texts_of_web_code() + texts_of_words()
