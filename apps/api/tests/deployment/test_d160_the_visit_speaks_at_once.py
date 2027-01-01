"""The visit to Google Cloud speaks at once (D-160).

The founder pasted the line of D-152 on a phone and saw an empty black page: it loaded the
whole repository before it said a word. Held here: the pasted line itself, run in a shell as
Cloud Shell has it, says a word before it loads anything, loads two files and the name and nothing else, and
leaves nothing behind; the visit says that Google may ask for permission before it asks Google;
an account that cannot see MarkX's project is named, with the way to the right one; whatever
takes long says that it goes on; and the test restore fetches for itself what it needs.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from markx.core.brand import BRAND
from tests.deployment.test_d152_google_visit import (
    ETHIOPIC,
    LINE,
    ROOT,
    VISIT,
    Phone,
    _nothing_left_behind,
    phone,
    world,
)
from tests.standins.google_visit import GoogleAndTheServer

__all__ = ["phone", "world"]  # the fixtures

SERVER = VISIT.parent / "google_visit_server.py"
CHOOSER = "https://accounts.google.com/AccountChooser?continue=https://shell.cloud.google.com"

# `curl` as the line uses it: GitHub's raw files are this checkout's own.
CURL = """#!{python} -IS
import pathlib, sys, time
time.sleep(0.5)
words = sys.argv[1:]
into = pathlib.Path(words[words.index("--output-dir") + 1])
into.mkdir()
for url in [w for w in words if w.startswith("https://")]:
    assert url.startswith({base!r}), url
    data = (pathlib.Path({root!r}) / url[len({base!r}):]).read_bytes()
    (into / url.rsplit("/", 1)[1]).write_bytes(data)
    with open({log!r}, "a") as log:
        print(url[len({base!r}):], len(data), file=log)
"""


def test_the_pasted_line_speaks_first_loads_its_files_and_leaves_nothing(
    world: GoogleAndTheServer, phone: Phone, tmp_path: Path
) -> None:
    loaded = tmp_path / "loaded"
    curl = world.bin / "curl"
    curl.write_text(CURL.format(
        python=world.python, root=str(ROOT), log=str(loaded),
        base="https://raw.githubusercontent.com/shumetmamo21-cyber/markx-marketplace/main/"))  # fmt: skip
    curl.chmod(0o755)
    (world.bin / "python3").symlink_to(world.python)
    (phone.home / "markx-visit").mkdir()
    (phone.home / "markx-visit" / "of-an-earlier-visit").write_text("x")
    process = subprocess.Popen(
        ["bash", "-c", LINE], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        encoding="utf-8", cwd="/",
        env={"PATH": f"{world.bin}:/usr/bin:/bin", "HOME": str(phone.home), "LANG": "C.UTF-8"},
    )  # fmt: skip
    assert process.stdout is not None
    assert "አንድ አፍታ / one moment" in process.stdout.readline()
    assert not loaded.exists()  # it spoke before anything had come
    text, _ = process.communicate("n\n" * 5 + "\n", timeout=60)
    assert process.returncode == 0, text
    assert text.lstrip().startswith("ሰላም!")
    assert text.count("left out") == 8
    files = dict(line.split() for line in loaded.read_text().splitlines())
    assert set(files) == {
        "infra/production/google_visit.py", "infra/production/google_visit_server.py",
        "brand/name.json",  # what the marketplace is called (D-196)
    }  # fmt: skip
    assert sum(map(int, files.values())) < 200_000
    assert not (phone.home / "markx-visit").exists()


def test_a_file_that_breaks_off_is_loaded_again_and_never_run(
    world: GoogleAndTheServer, phone: Phone, tmp_path: Path
) -> None:
    """With the real `curl`: the first file breaks off, the second would arrive whole."""
    half = VISIT.read_bytes()
    asked: list[str] = []

    class GitHub(BaseHTTPRequestHandler):
        def log_message(self, *_: object) -> None:
            pass

        def do_GET(self) -> None:
            name = self.path.rsplit("/", 1)[1]
            asked.append(name)
            data = (ROOT / self.path.split("/main/", 1)[1]).read_bytes()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(half[:30_000] if len(asked) == 1 else data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), GitHub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    (world.bin / "python3").symlink_to(world.python)
    line = LINE.replace(
        "https://raw.githubusercontent.com", f"http://127.0.0.1:{server.server_address[1]}"
    )
    done = subprocess.run(
        ["bash", "-c", line], input="n\n" * 5 + "\n", capture_output=True, text=True, check=False,
        timeout=60, encoding="utf-8",
        env={"PATH": f"{world.bin}:/usr/bin:/bin", "HOME": str(phone.home), "LANG": "C.UTF-8",
             "NO_PROXY": "*", "no_proxy": "*"},
    )  # fmt: skip
    server.shutdown()
    server.server_close()
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.count("አሁንም እየሞከርኩ ነው / still trying") == 1
    assert asked == ["google_visit.py", "google_visit.py", "google_visit_server.py", "name.json"]
    assert done.stdout.count("left out") == 8


def test_a_folder_that_holds_something_else_is_not_removed(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    folder = phone.home / "markx-visit"
    folder.mkdir()
    for file in (VISIT, SERVER):
        (folder / file.name).write_bytes(file.read_bytes())
    (folder / "my-notes.txt").write_text("mine")
    done = _run(world, phone, folder / "google_visit.py")
    assert done.returncode == 0, done.stdout
    assert (folder / "my-notes.txt").read_text() == "mine"


def _run(world: GoogleAndTheServer, phone: Phone, script: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [world.python, str(script)], input="n\n" * 5 + "\n", capture_output=True, text=True,
        check=False, timeout=60, encoding="utf-8",
        env={"PATH": f"{world.bin}:/usr/bin:/bin", "HOME": str(phone.home), "LANG": "C.UTF-8"},
    )  # fmt: skip


def test_the_two_files_know_each_other(
    world: GoogleAndTheServer, phone: Phone, tmp_path: Path
) -> None:
    """A new version that arrives between the two begins no visit."""
    named = re.search(r'^SERVER_FILE = "([0-9a-f]{64})"$', VISIT.read_text(encoding="utf-8"), re.M)
    assert named is not None
    assert named.group(1) == hashlib.sha256(SERVER.read_bytes()).hexdigest(), (
        "google_visit_server.py changed: write its new SHA-256 into SERVER_FILE"
    )
    folder = tmp_path / "two"
    folder.mkdir()
    (folder / VISIT.name).write_bytes(VISIT.read_bytes())
    for other in (None, SERVER.read_bytes()[:-9]):
        if other is not None:
            (folder / SERVER.name).write_bytes(other)
        done = _run(world, phone, folder / VISIT.name)
        assert done.returncode == 1
        assert "paste the same line again in 5 minutes" in done.stdout
        assert "ያንኑ መስመር እንደገና ይለጥፉ" in done.stdout
        assert world.calls == []


def test_it_says_that_google_may_ask_before_it_asks_google(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    seen: list[str] = []

    def when_called(_: str) -> None:
        time.sleep(0.3)
        seen.append(phone.seen)

    world.on_call = when_called
    assert phone.visit().code == 0
    first = seen[0]
    assert first.lstrip().startswith("ሰላም!")
    for words in ("«Authorize» የሚለውን ይጫኑ", 'press "Authorize"'):
        assert words in first


def test_an_account_that_does_not_see_the_project_is_named_with_the_way_to_the_right_one(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    world.sees_the_project, world.account = False, "my.other.account@example.com"
    done = phone.visit()
    assert done.code == 1
    assert "The Google account that is open now is my.other.account@example.com." in done.text
    assert "አሁን የተከፈተው የጎግል መለያ my.other.account@example.com ነው" in done.text
    assert done.text.count(CHOOSER) == 2
    assert CHOOSER in (ROOT / "docs/runbooks/one-visit-to-google-cloud.md").read_text("utf-8")
    assert "Nothing was changed. What to do stands above." in done.text
    assert "Shall I do this now" not in done.text
    assert world.calls == ["gcloud auth list", "gcloud projects describe"]
    # The line for the architect names no account.
    assert len(done.lines) == 1
    assert "the_project_is_not_shown" in done.lines[0]
    assert "my.other.account" not in done.lines[0]
    _nothing_left_behind(phone)


def test_no_account_at_all_is_said_too(world: GoogleAndTheServer, phone: Phone) -> None:
    world.account = ""
    done = phone.visit()
    assert "No Google account is open here: paste the same line again" in done.text
    assert "እዚህ የተከፈተ የጎግል መለያ የለም" in done.text
    assert world.calls == ["gcloud auth list"]


SOON = {"MARKX_VISIT_TEST_PATIENCE": "0.4"}


def test_what_takes_long_says_that_it_goes_on(world: GoogleAndTheServer, phone: Phone) -> None:
    def slowly(what: str) -> None:
        if what == "gcloud projects describe":
            time.sleep(1.2)

    world.on_call = slowly
    text = phone.visit(environ=SOON).text
    said = text[text.index("አሁን ጎግልን እጠይቃለሁ") : text.index("1 / 8")]
    assert "still working" in said
    assert "አሁንም እየሠራሁ ነው" in said
    # Google's question may be what it waits for.
    assert re.search(r'still working, \d+ s\. If Google is asking .* "Authorize"', said)


def test_many_short_calls_in_a_row_say_it_as_well(world: GoogleAndTheServer, phone: Phone) -> None:
    world.on_call = lambda what: time.sleep(0.15) if what.startswith("gcloud storage") else None
    done = phone.visit("pictures", environ=SOON)
    assert done.code == 0, done.text
    assert "still working" in done.text[done.text.index("1 / 8") : done.text.index("2 / 8")]


def test_nothing_appears_while_the_founder_is_asked(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    def slow_to_answer(_: str) -> str:
        time.sleep(1.2)
        return "n"

    done = phone.visit(environ=SOON, rules=[("Shall I do this now", slow_to_answer)])
    assert done.code == 0
    for prompt in done.prompts:
        assert "still working" not in prompt


@pytest.mark.parametrize("known", [True, False])
def test_the_drill_fetches_only_what_it_needs_and_knows_no_other_copy(
    world: GoogleAndTheServer, phone: Phone, tmp_path: Path, known: bool
) -> None:
    """The release of the server; when GitHub does not have it, the newest version. The two
    loaded files have no repository around them."""
    folder = tmp_path / "alone"
    folder.mkdir()
    for file in (VISIT, SERVER):
        (folder / file.name).write_bytes(file.read_bytes())
    program = (
        "import sys; sys.path.insert(0, sys.argv[1]); import google_visit as g\n"
        "v = g.Visit(); code = g._the_code(v, sys.argv[2])\n"
        "print(*sorted(str(p.relative_to(code)) for p in code.rglob('*')"
        " if p.is_file() and '.git' not in p.parts), sep='\\n')\n"
        "import shutil; shutil.rmtree(v.work)"
    )
    done = subprocess.run(
        [world.python, "-c", program, str(folder), world.commit if known else "0" * 40],
        capture_output=True, text=True, check=False, timeout=60,
        env={"PATH": "/usr/bin:/bin", "HOME": str(phone.home), "MARKX_VISIT_TEST": "1",
             "MARKX_VISIT_TEST_REPOSITORY": f"file://{world.server_root}/opt/markx"},
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert "apps/api/README" in done.stdout
    assert "infra/backup/recovery-host.sh" in done.stdout
    assert "docs/" not in done.stdout


def test_a_repository_that_does_not_answer_is_said(world: GoogleAndTheServer, phone: Phone) -> None:
    done = phone.visit("drill", environ={"MARKX_VISIT_TEST_REPOSITORY": "/nowhere"})
    assert "code_not_fetched | git fetch: " in done.lines[0]
    assert f"{BRAND}'s code could not be fetched from GitHub" in done.text
    assert world.drills == []
    _nothing_left_behind(phone)


def test_every_new_sentence_stands_in_both_languages(
    world: GoogleAndTheServer, phone: Phone
) -> None:
    done = phone.visit(environ=SOON)
    for block in done.text.split("\n\n"):
        if re.search(r"[A-Za-z]{4,} [A-Za-z]{2,}", block):
            assert ETHIOPIC.search(block) or block.startswith(" "), block
