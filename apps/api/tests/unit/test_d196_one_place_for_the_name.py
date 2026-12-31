"""The name of the marketplace stands in one place, and a text that writes it out fails here (D-196)."""

from __future__ import annotations

import ast
import importlib
import json
import pkgutil
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

import markx
from markx.core import brand
from markx.core.brand import EVER, NOW, Name, as_first_named, marked, named, with_name

ROOT = Path(__file__).resolve().parents[4]
API = ROOT / "apps" / "api"
MAKE = ROOT / "brand" / "make.py"
# Today's name and each before it, in both kinds of letters, as words of their own.
# A name that is an ordinary word too cannot be told from the word (`common`, brand/make.py).
WRITTEN = re.compile(
    "|".join(
        [
            rf"(?<![A-Za-z]){re.escape(one.latin)}(?![a-z])"
            for one in EVER
            if "latin" not in one.common
        ]
        + [re.escape(one.amharic) for one in EVER if "amharic" not in one.common]
    )
    or "(?!)"
)
# What engineers call the program: a browser's, a server's or a provider's log has it, no page.
OF_ENGINEERS = re.compile(r"X-MarkX-Client|MarkX-Push/1|MarkX-SMS/1|MarkX API")
# How one name is also written, for the shops that may not have it.
ITS_OWN = {"markx/sellers/names.py": ("ALSO_WRITTEN",)}


def _strings(file: Path, skip: tuple[str, ...] = ()) -> Iterator[tuple[int, str]]:
    """Every string of the code that is no comment, no docstring and no description for whoever
    writes a program against the API."""
    tree = ast.parse(file.read_text(encoding="utf-8"))
    left_out: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            left_out.add(id(node.value))
        if isinstance(node, ast.keyword) and node.arg == "description":
            left_out |= {id(one) for one in ast.walk(node.value)}
        if isinstance(node, ast.Assign) and any(
            isinstance(one, ast.Name) and one.id in skip for one in node.targets
        ):
            left_out |= {id(one) for one in ast.walk(node.value)}
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in left_out
        ):
            yield node.lineno, node.value


def _written_out(file: Path) -> list[str]:
    relative = file.relative_to(ROOT).as_posix()
    skip = ITS_OWN.get(relative.removeprefix("apps/api/"), ())
    return [
        f"{relative}:{line}: {text[:80]}"
        for line, text in _strings(file, skip)
        if WRITTEN.search(OF_ENGINEERS.sub("", text))
    ]


def test_no_text_of_the_api_writes_the_name_out() -> None:
    found = [one for file in sorted((API / "markx").rglob("*.py")) for one in _written_out(file)]
    assert found == [], "write [[brand]] or {BRAND} (brand/README.md)"


def test_nor_what_the_founder_reads_on_the_way() -> None:
    """The visit to Google Cloud, the look from outside, and what a launch says."""
    production = ROOT / "infra" / "production"
    files = [
        production / "google_visit.py",
        production / "google_visit_server.py",
        ROOT / ".github" / "scripts" / "outside_check.py",
    ]
    assert [one for file in files for one in _written_out(file)] == []
    for script in ("launch.sh", "deploy.sh"):
        said = [
            line
            for line in (production / script).read_text(encoding="utf-8").splitlines()
            if not line.lstrip().startswith("#") and WRITTEN.search(line.split("  # ")[0])
        ]
        assert said == [], script


@pytest.mark.parametrize(
    "file",
    [
        "apps/web/messages/en.json",
        "apps/web/messages/am.json",
        "apps/api/markx/amharic/texts.json",
        *(f"apps/api/markx/rules/drafts/{kind}.{language}.md"
          for kind in ("buyers", "shops", "privacy", "returns") for language in ("en", "am")),
    ],
)  # fmt: skip
def test_no_file_of_texts_writes_the_name_out(file: str) -> None:
    text = (ROOT / file).read_text(encoding="utf-8")
    assert [m.group() for m in WRITTEN.finditer(text)] == []
    # A mark that nobody knows would stand on the page as it is.
    assert set(re.findall(r"\[\[[^\]]*\]\]", text)) <= {
        "[[brand]]", "[[a brand]]", "[[A brand]]", "[[brand:am]]",
    }  # fmt: skip


def test_the_look_from_outside_has_the_name_beside_it_and_knows_the_ones_before() -> None:
    """The live site keeps its old name until the new version is there: that is no alarm."""
    steps = yaml.safe_load((ROOT / ".github/workflows/outside-check.yml").read_text())["jobs"]
    (checkout,) = [
        step
        for job in steps.values()
        for step in job["steps"]
        if step.get("uses", "").startswith("actions/checkout")
    ]
    assert "brand" in checkout["with"]["sparse-checkout"].split()
    code = (ROOT / ".github" / "scripts" / "outside_check.py").read_text(encoding="utf-8")
    assert 'for one in (_NAME, *_NAME["earlier"])' in code


def _texts_in(value: Any, seen: set[int], deep: int = 0) -> Iterator[str]:
    if id(value) in seen or deep > 6:
        return
    seen.add(id(value))
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, one in value.items():
            yield from _texts_in(key, seen, deep + 1)
            yield from _texts_in(one, seen, deep + 1)
    elif isinstance(value, list | tuple | set | frozenset):
        for one in value:
            yield from _texts_in(one, seen, deep + 1)
    elif hasattr(value, "__dataclass_fields__") and not isinstance(value, type):
        for key in value.__dataclass_fields__:
            yield from _texts_in(getattr(value, key, None), seen, deep + 1)


def test_no_mark_is_left_in_what_the_program_holds() -> None:
    """Whoever writes `[[brand]]` into a text has to fill it in where the text is made."""
    left: list[str] = []
    for module in pkgutil.walk_packages(markx.__path__, "markx."):
        if module.name.endswith("__main__") or module.name == "markx.core.brand":
            continue
        loaded = importlib.import_module(module.name)
        for key, value in vars(loaded).items():
            if key.startswith("__") or key == "_WRITTEN" or isinstance(value, type(sys)):
                continue
            left += [
                f"{module.name}.{key}: {text[:60]}"
                for text in _texts_in(value, set())
                if brand.MARKS.search(text)
            ]
    assert left == []


def test_everything_that_follows_from_the_name_is_made() -> None:
    """The copies for the programs, the icons and the picture of a link."""
    done = subprocess.run([sys.executable, str(MAKE), "--check"], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def _make() -> Any:
    sys.path.insert(0, str(MAKE.parent))
    try:
        return importlib.import_module("make")
    finally:
        sys.path.remove(str(MAKE.parent))


@pytest.mark.parametrize(
    ("latin", "amharic", "short", "file", "article"),
    [
        ("Zuq", "ዙቅ", "ZQ", "zuq", "a"),
        ("Ovelindasquare", "ኦቨሊንዳስኴር", "OV", "ovelindasquare", "an"),
        ("Abuvo Telisk", "አቡቮ ተሊስክ", "AT", "abuvotelisk", "an"),
    ],
)
def test_another_name_and_back(
    latin: str, amharic: str, short: str, file: str, article: str
) -> None:
    make = _make()
    first = {
        "latin": "MarkX", "amharic": "ማርክኤክስ", "file": "markx", "short": "MX", "article": "a",
        "common": [], "earlier": [],
        "first": {"latin": "MarkX", "amharic": "ማርክኤክስ", "short": "MX", "article": "a"},
    }  # fmt: skip
    new = make.renamed(first, latin, amharic, short, None)
    assert {key: new[key] for key in ("latin", "amharic", "short", "file", "article")} == {
        "latin": latin, "amharic": amharic, "short": short, "file": file, "article": article,
    }  # fmt: skip
    assert [one["latin"] for one in new["earlier"]] == ["MarkX"]
    back = make.renamed(new, "MarkX", "ማርክኤክስ", "MX", None)
    assert {**back, "earlier": []} == first
    assert [one["latin"] for one in back["earlier"]] == [latin]
    made = make.everything(new, (ROOT / "brand" / "sign.svg").read_text(encoding="utf-8"))
    of_the_web = json.loads(made[ROOT / "apps" / "web" / "src" / "lib" / "name.json"])
    assert "MarkX" not in json.dumps(of_the_web), "a visitor's browser gets no earlier name"
    assert of_the_web["shorts"] == [short, "MX"]


def _now() -> dict[str, Any]:
    return dict(json.loads((ROOT / "brand" / "name.json").read_text(encoding="utf-8")))


def test_a_corrected_spelling_or_other_letters_keep_what_was_in_use() -> None:
    """Orders were given the letters, and shops may not take the spelling."""
    make = _make()
    first = make.renamed(_now(), "Abuvo Telisk", "አቡቮ ተሊስክ", "AT", None)
    letters = make.renamed(first, "Abuvo Telisk", "አቡቮ ተሊስክ", "AB", None)
    assert letters["short"] == "AB"
    assert "AT" in [one["short"] for one in letters["earlier"]]
    spelling = make.renamed(letters, "Abuvo Telisk", "አቡቮ ቴሊስክ", "AB", None)
    assert "አቡቮ ተሊስክ" in [one["amharic"] for one in spelling["earlier"]]
    made = make.everything(spelling, (ROOT / "brand" / "sign.svg").read_text(encoding="utf-8"))
    of_the_web = json.loads(made[ROOT / "apps" / "web" / "src" / "lib" / "name.json"])
    assert of_the_web["shorts"][:2] == ["AB", "AT"]
    # The same command twice changes nothing more.
    assert make.renamed(spelling, "Abuvo Telisk", "አቡቮ ቴሊስክ", "AB", None) == spelling


def test_back_again_and_every_text_is_known_as_before() -> None:
    make = _make()
    there = make.renamed(_now(), "Zuq", "ዙቅ", "ZQ", None)
    back = make.renamed(there, NOW.latin, NOW.amharic, NOW.short, None)
    assert _now()["first"] == there["first"] == back["first"]


def test_a_name_that_is_an_ordinary_word_is_said_so() -> None:
    """Then no check can tell the name from the word, and the guards leave it out."""
    make = _make()
    assert make.renamed(_now(), "Gebeya", "ገበያ", "GB", None)["common"] == ["amharic"]
    assert make.renamed(_now(), "Zuq", "ዙቅ", "ZQ", None)["common"] == []
    # One that comes back is what it was; its texts have marks, and nobody asks them again.
    there = make.renamed(_now(), "Gebeya", "ገበያ", "GB", None)
    back = make.renamed(there, NOW.latin, NOW.amharic, NOW.short, None)
    assert back["common"] == _now()["common"]


@pytest.mark.parametrize(
    ("latin", "amharic", "short"),
    [
        ("A", "ሀ", "AA"),  # too short
        ("Fifteen letters", "ሀለ", "FL"),  # too long for the header
        ("Zuq!", "ዙቅ", "ZQ"),
        ("Zuq", "Zuq", "ZQ"),
        ("Zuq", "ዙቅ", "Z"),
        ("Zuq", "ዙቅ", "Z1"),
        ("A Zuq Shop", "ዙቅ", "ZQ"),  # three words
    ],
)
def test_what_can_be_no_name(latin: str, amharic: str, short: str) -> None:
    make = _make()
    now = json.loads((ROOT / "brand" / "name.json").read_text(encoding="utf-8"))
    with pytest.raises(make.NotAName):
        make.renamed(now, latin, amharic, short, None)


ADER = Name("Ader Gebeya", "አደር ገበያ", "AG", "an")


def test_a_sentence_stays_right_with_any_name() -> None:
    said = "[[A brand]] bill, [[a brand]] bill, [[brand]]'s bill"
    assert with_name(said, ADER) == "An Ader Gebeya bill, an Ader Gebeya bill, Ader Gebeya's bill"
    joined = "የ[[brand:am]]ን፣ በ[[brand:am]]፣ ለ[[brand:am]]ም፣ ከ[[brand:am]]ና"
    assert with_name(joined, ADER) == "የአደር ገበያን፣ በአደር ገበያ፣ ለአደር ገበያም፣ ከአደር ገበያና"
    assert named({"a": ["[[brand]]", ("[[brand:am]]",)]}) == {"a": [NOW.latin, (NOW.amharic,)]}


def test_no_english_text_has_a_or_an_before_the_bare_name() -> None:
    """ "a [[brand]] bill" would be wrong with a name that begins with a vowel."""
    wrong = re.compile(r"\b[Aa]n? (\[\[brand\]\]|\{BRAND\})")
    for file in [*(API / "markx").rglob("*.py"), *(API / "markx" / "rules").rglob("*.en.md"),
                 ROOT / "apps" / "web" / "messages" / "en.json"]:  # fmt: skip
        assert wrong.search(file.read_text(encoding="utf-8")) is None, file


def test_a_correction_finds_its_text_again() -> None:
    like = "የ[[brand:am]] ሰራተኞች [[brand:am]]ን"
    assert (
        marked(with_name("እነዚህ የ[[brand:am]] ሰራተኞች ናቸው", NOW), like)
        == "እነዚህ የ[[brand:am]] ሰራተኞች ናቸው"
    )
    first = brand.FIRST
    assert as_first_named("[[A brand]] text of [[brand]]") == (
        f"{first.article.capitalize()} {first.latin} text of {first.latin}"
    )
