"""Puts the corrections that the founder took into the right files (D-157).

    uv run python -m scripts.take_amharic corrections.json           (in apps/api)
    uv run python -m scripts.take_amharic --look corrections.json    changes nothing

`corrections.json` is what `infra/production/deploy.sh amharic-corrections` printed on the
server. Each correction names the Amharic as it was, the English and the better text; it is
put wherever exactly that pair stands: in the messages of the web app, in the modules that
write to Telegram, by email and by SMS, and in the few words of the web app's own code.

A correction that does not fit is refused, said with its reason, and nothing of it is written:
the text is not there any more, something in curly brackets is missing or new, there is no
Amharic in it, or it is a name that stands in the database (`IN_THE_DATABASE`).
The others are put in all the same. Afterwards the list of the texts is written anew; run the
tests, and look at the difference before it is committed (docs/runbooks/amharic-corrections.md).

Exit status: 0 every correction is in, 3 some were refused, 2 the list cannot be read.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from markx.amharic.texts import LETTER, brackets
from markx.core.brand import EVER, marked, with_name
from scripts.amharic_sources import AMHARIC_COLUMN, API, Found, every_text

LINE = 84  # characters of one piece of a long text in Python, before what stands around it
LONGEST = 2000
# Names that staff gave: where to give them another one.
IN_THE_DATABASE = {
    "category": "change it in the staff area, under “Catalogue setup”",
    "region": "change it in the staff area, under “Places”",
    "town": "change it in the staff area, under “Places”",
    "zone": "change it in the staff area, under “Addis Ababa: areas and prices”",
    "area": "make a new one in the staff area, under “Addis Ababa: areas and prices”, and switch this one off",
    "attribute": "change it in the staff area, under “Catalogue setup”",
    "word": "change it in the staff area, under “Search”",
    "option": "change it in the staff area, under “Catalogue setup”, beside its detail",
}


def _say(line: str) -> None:
    sys.stdout.write(line + "\n")


class DoesNotFit(ValueError):
    pass


def _entries(raw: str) -> list[dict[str, str]]:
    """Only the four texts of each entry, and nothing that is no text."""
    data = json.loads(raw)
    entries = data["taken"] if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise ValueError("no list called “taken”")
    out = []
    for one in entries:
        if not isinstance(one, dict) or not all(
            isinstance(one.get(key), str) for key in ("am", "en", "better", "where")
        ):
            raise ValueError("an entry without am, en, better and where")
        out.append({key: one[key] for key in ("am", "en", "better", "where")})
    return out


def _check(am: str, better: str) -> None:
    """The page has checked the same; what comes from a file is checked again."""
    if not LETTER.search(better):
        raise DoesNotFit("there is no Amharic in it")
    if brackets(better) != brackets(am):
        wanted = ", ".join(sorted(brackets(am))) or "nothing"
        raise DoesNotFit(f"in curly brackets it must have: {wanted}")
    rest = better
    for one in brackets(better):
        rest = rest.replace(one, "")
    if "{" in rest or "}" in rest:
        raise DoesNotFit("a curly bracket too many")
    if len(better) > LONGEST or better != better.strip():
        raise DoesNotFit("too long, or with spaces around it")
    if any(ord(sign) < 32 and sign != "\n" for sign in better) or (
        "\n" in better and "\n" not in am
    ):
        raise DoesNotFit("a sign that no text of MarkX has, or a new line")


# -- writing it where it stands ------------------------------------------------------------


def _in_json(text: str, changes: list[tuple[Found, str]]) -> str:
    tree: Any = json.loads(text)
    if json.dumps(tree, ensure_ascii=False, indent=2) + "\n" != text:
        raise SystemExit("am.json is written in another way than it was: nothing is changed")
    for found, better in changes:
        at = tree
        for key in found.key[:-1]:
            at = at[key]
        at[found.key[-1]] = better.join(found.around)
    return json.dumps(tree, ensure_ascii=False, indent=2) + "\n"


def _python_pieces(better: str, names: dict[str, str], marks: dict[str, str]) -> list[str]:
    """The text as string literals, one to a line; `f` only where something is filled in."""
    lines, piece = [], ""
    for word in re.findall(r"\S*\s|\S+$", better):
        if piece and len(piece) + len(word) > LINE:
            lines.append(piece)
            piece = ""
        piece += word
        if word.endswith("\n"):
            lines.append(piece)
            piece = ""
    lines += [piece] if piece else []
    out = []
    for line in lines:
        written = line.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        filled = False
        for mark, code in marks.items():
            if mark in written:
                written, filled = written.replace(mark, code), True
        for name, code in names.items():
            if f"{{{name}}}" in written:
                written, filled = written.replace(f"{{{name}}}", code), True
        out.append(f'{"f" if filled else ""}"{written}"')
    return out


# How the name is written in the pieces of an f-string.
_IN_F_STRINGS = {
    "[[brand:am]]": "{BRAND_AM}", "[[brand]]": "{BRAND}",
    "[[a brand]]": "{A_BRAND}", "[[A brand]]": "{A_BRAND_FIRST}",
}  # fmt: skip


def _in_code(text: str, changes: list[tuple[Found, str]], *, python: bool) -> str:
    for found, better in sorted(changes, key=lambda one: one[0].span, reverse=True):
        start, end = found.span
        names = dict(found.names)
        by_name = "BRAND" in text[start:end]  # the name stands there by its name, not as a mark
        if python:
            marks = _IN_F_STRINGS if by_name else {}
            pieces = _python_pieces(better.join(found.around), names, marks)
            # In brackets of its own a text may take several lines wherever it stands.
            new = pieces[0] if len(pieces) == 1 else "(" + "\n".join(pieces) + ")"
        else:
            for name, code in names.items():
                better = better.replace(f"{{{name}}}", code)
            for mark, code in _IN_F_STRINGS.items():
                better = better.replace(mark, f"${code}")
            quote = text[start]
            new = f"{quote}{better}{quote}"
        text = text[:start] + new + text[end:]
    return text


def _in_words(text: str, changes: list[tuple[Found, str]]) -> str:
    """Several words for one meaning, however the reader parted them."""
    lines = text.split("\n")
    at = {line.split("\t")[1]: number for number, line in enumerate(lines) if line}
    for found, better in changes:
        assert found.word is not None
        columns = lines[at[found.word]].split("\t")
        columns[AMHARIC_COLUMN] = "; ".join(
            one.strip() for one in re.split("[;,፣፤]", better) if one.strip()
        )
        lines[at[found.word]] = "\t".join(columns)
    return "\n".join(lines)


def _places() -> dict[tuple[str, str], list[Found]]:
    out: dict[tuple[str, str], list[Found]] = defaultdict(list)
    for found in every_text():
        # As whoever read it saw it, under this name or an earlier one (D-196).
        for read in {(with_name(found.am, name), with_name(found.en, name)) for name in EVER}:
            out[read].append(found)
    return out


def take(entries: list[dict[str, str]]) -> tuple[dict[Path, str], list[str], list[str]]:
    """The files as they should be, what was put in, and what was refused."""
    places = _places()
    by_file: dict[Path, list[tuple[Found, str]]] = defaultdict(list)
    took, refused, seen = [], [], set()
    for one in entries:
        am, en, better = one["am"], one["en"], one["better"]
        name = f"{am[:60]}{'…' if len(am) > 60 else ''} ({en[:60]}{'…' if len(en) > 60 else ''})"
        try:
            kind = one["where"].partition(":")[0]
            if kind in IN_THE_DATABASE and one["where"] != kind:
                raise DoesNotFit(f"{one['where']} stands in the database: {IN_THE_DATABASE[kind]}")
            if (am, en) in seen:
                raise DoesNotFit("two corrections for one text")
            _check(am, better)
            if (am, en) not in places:
                raise DoesNotFit("no such text stands in this version, or it was changed")
            if any(one.file.suffix in (".ts", ".tsx") for one in places[am, en]) and any(
                sign in better for sign in '"`\\\n$'
            ):
                raise DoesNotFit("it stands in the web app's own code: put it in by hand")
            seen.add((am, en))
            for found in places[am, en]:
                by_file[found.file].append((found, marked(better, found.am)))
            took.append(f"{name}: in {', '.join(found.place for found in places[am, en])}")
        except DoesNotFit as reason:
            refused.append(f"{name}: {reason}")
    files = {}
    for file, changes in by_file.items():
        text = file.read_text(encoding="utf-8")
        if file.suffix == ".json":
            files[file] = _in_json(text, changes)
        elif file.suffix == ".tsv":
            files[file] = _in_words(text, changes)
        else:
            files[file] = _in_code(text, changes, python=file.suffix == ".py")
    return files, took, refused


def main(argv: list[str]) -> int:
    look = "--look" in argv
    names = [one for one in argv if one != "--look"]
    if len(names) != 1:
        sys.stderr.write("usage: python -m scripts.take_amharic [--look] corrections.json\n")
        return 2
    try:
        entries = _entries(Path(names[0]).read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError) as problem:
        sys.stderr.write(f"The list cannot be read: {problem}\n")
        return 2
    files, took, refused = take(entries)
    for line in took:
        _say(f"{'fits    ' if look else 'put in  '}{line}")
    for line in refused:
        _say(f"REFUSED {line}")
    if not look and files:
        for file, text in files.items():
            file.write_text(text, encoding="utf-8")
        # In a new process: this one still has the old words.
        subprocess.run([sys.executable, "-m", "scripts.amharic_texts"], check=True, cwd=API)
        _say("Changed: " + ", ".join(sorted(str(one.relative_to(API.parent)) for one in files)))
        _say("Next: uv run ruff format ., the tests of both apps, and a look at the difference.")
    return 3 if refused else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
