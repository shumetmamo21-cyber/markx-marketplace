"""D-157: the list of the Amharic texts is complete and current, and a correction that was
taken goes back to where the text stands, or is refused with its reason."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from markx.amharic import texts
from markx.core.brand import named
from scripts import amharic_sources, amharic_texts, take_amharic
from scripts.amharic_sources import every_text

BETTER = " ደህና"


@pytest.fixture
def copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The files that hold texts, to be written into."""
    api, web = tmp_path / "apps" / "api", tmp_path / "apps" / "web"
    only_code = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(amharic_sources.API / "markx", api / "markx", ignore=only_code)
    shutil.copytree(amharic_sources.WEB / "src", web / "src")
    shutil.copytree(amharic_sources.WEB / "messages", web / "messages")
    monkeypatch.setattr(amharic_sources, "API", api)
    monkeypatch.setattr(amharic_sources, "WEB", web)
    monkeypatch.setattr(amharic_sources, "MESSAGES_AM", web / "messages" / "am.json")
    monkeypatch.setattr(amharic_sources, "MESSAGES_EN", web / "messages" / "en.json")
    return tmp_path


def _entry(am: str, en: str, better: str, where: str = "here") -> dict[str, str]:
    return {"am": am, "en": en, "better": better, "where": where}


def test_the_list_is_the_one_of_this_version() -> None:
    made = amharic_texts.as_file(amharic_texts.build())
    assert made == amharic_texts.LIST.read_text(encoding="utf-8"), (
        "a text was changed: run `node scripts/where-texts.mjs` in apps/web and "
        "`uv run python -m scripts.amharic_texts` in apps/api"
    )


def test_every_amharic_word_in_the_messages_is_in_the_list() -> None:
    listed = {(one["am"], one["en"]) for one in json.loads(amharic_texts.LIST.read_text("utf-8"))}
    am = dict(amharic_sources.leaves(json.loads(amharic_sources.MESSAGES_AM.read_text("utf-8"))))
    en = dict(amharic_sources.leaves(json.loads(amharic_sources.MESSAGES_EN.read_text("utf-8"))))
    amharic = {key for key, text in am.items() if amharic_sources.is_amharic(text)}
    assert len(amharic) > 3000
    missing = {(am[key].strip(), en[key].strip()) for key in amharic} - listed
    # The language's own name, which is the same on an English page.
    assert missing == {("አማርኛ", "አማርኛ")}


def test_no_module_with_amharic_is_forgotten() -> None:
    """Counted without the parser: a module is listed, or stands among those that are not."""
    listed = {found.place.split(":")[0] for found in amharic_sources.texts_of_code()}
    left_out = amharic_sources.ARCHITECT | amharic_sources.COMPARED
    for file in (amharic_sources.API / "markx").rglob("*.py"):
        code = re.sub(r'""".*?"""|#[^\n]*', "", file.read_text(encoding="utf-8"), flags=re.S)
        relative = file.relative_to(amharic_sources.API).as_posix()
        if amharic_sources.is_amharic(code):
            assert relative in listed | left_out, relative


def test_every_name_in_brackets_is_a_word() -> None:
    """What a reader is asked to leave as it is, and what the page finds, are the same."""
    for one in texts._of_the_program():
        assert one.am.count("{") == one.am.count("}") == len(re.findall(r"\{\w+\}", one.am)), one


def test_every_text_can_be_corrected_where_it_stands(copy: Path) -> None:
    """Every one of them at once, written into a copy and read again."""
    before = every_text()
    # As whoever read them saw them, with the name in it (D-196).
    pairs = {(named(one.am), named(one.en)) for one in before}
    entries = [_entry(am, en, am + BETTER) for am, en in sorted(pairs)]
    files, took, refused = take_amharic.take(entries)
    assert refused == []
    assert len(took) == len(pairs) > 3000
    assert {file.suffix for file in files} == {".json", ".py", ".ts", ".tsv"}
    for file, text in files.items():
        assert copy in file.parents
        file.write_text(text, encoding="utf-8")
    after = every_text()
    assert len(after) == len(before)
    for old, new in zip(before, after, strict=True):
        assert (new.am, new.en, new.around) == (old.am + BETTER, old.en, old.around), old


def test_a_long_text_with_something_filled_in_goes_into_code_that_runs(copy: Path) -> None:
    long = "ቃል " * 60
    entry = next(one for one in every_text() if one.en.startswith("The link works once, for"))
    better = f'{long}«{{lives}}» "ሁለት" {long}{{where}}'.strip()
    files, _, refused = take_amharic.take([_entry(named(entry.am), named(entry.en), better)])
    assert refused == []
    [(file, text)] = files.items()
    file.write_text(text, encoding="utf-8")
    said = subprocess.run(
        [sys.executable, "-c",
         "from markx.notifications.email_texts import _confirm_words as w;"
         "print(w('am', 24, False, False).after[0])"],
        cwd=copy / "apps" / "api", capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    assert said.startswith(long)
    assert '«24 ሰዓት» "ሁለት"' in said
    assert "{" not in said


@pytest.mark.parametrize(
    ("better", "why"),
    [
        ("ዕቃዎች", "{count}"),
        ("{count} {name} ዕቃዎች", "{count}"),
        ("{count} } ዕቃዎች", "a curly bracket too many"),
        ("{count} items", "no Amharic"),
        ("{count}\nዕቃዎች", "new line"),
        ("{count} ዕቃዎች ", "spaces"),
    ],
)
def test_what_does_not_fit_is_refused_and_the_others_go_in(better: str, why: str) -> None:
    by_english = {one.en: one for one in every_text()}
    items, cart = by_english["{count} items"], by_english["Your cart"]
    files, took, refused = take_amharic.take(
        [_entry(items.am, items.en, better), _entry(cart.am, cart.en, "ጋሪ")]
    )
    assert len(took) == 1
    assert len(refused) == 1
    assert why in refused[0]
    [(file, text)] = files.items()
    assert file == amharic_sources.MESSAGES_AM
    assert json.loads(text)["cart"]["title"] == "ጋሪ"


def test_a_text_that_is_not_there_and_a_category_are_refused() -> None:
    cart = next(one for one in every_text() if one.en == "Your cart")
    files, took, refused = take_amharic.take(
        [
            _entry(cart.am + "x", cart.en, "ጋሪ"),
            _entry("ስልኮች", "Phones", "ስልክ", "category:phones"),
            _entry(cart.am, cart.en, "ጋሪ"),
            _entry(cart.am, cart.en, "ሌላ ጋሪ"),
            _entry("ሩቅ", "Far", "በጣም ሩቅ", "zone:far"),
        ]
    )
    assert (len(files), len(took)) == (1, 1)
    assert "no such text" in refused[0]
    assert "Catalogue setup" in refused[1]
    assert "two corrections" in refused[2]
    assert "Addis Ababa: areas and prices" in refused[3]


def test_the_command_changes_nothing_when_it_only_looks(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cart = next(one for one in every_text() if one.en == "Your cart")
    file = tmp_path / "corrections.json"
    before = amharic_sources.MESSAGES_AM.read_bytes()
    file.write_text(
        json.dumps({"taken": [_entry(cart.am, cart.en, "ጋሪ"), _entry("ሀ", "a", "ለ")]}), "utf-8"
    )
    assert take_amharic.main(["--look", str(file)]) == 3
    said = capsys.readouterr().out
    assert "fits" in said
    assert "REFUSED" in said
    assert amharic_sources.MESSAGES_AM.read_bytes() == before
    file.write_text("no list", "utf-8")
    assert take_amharic.main([str(file)]) == 2
