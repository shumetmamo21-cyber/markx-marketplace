"""One visit to Google Cloud (D-152): the steps that need the founder's own account.

The founder opens Google Cloud Shell on a phone and pastes one line
(docs/runbooks/one-visit-to-google-cloud.md). It says a word at once and loads the two
files that the visit needs, this one, `google_visit_server.py` and the name (D-196), and nothing
else (D-160):

    cd ~ && echo "አንድ አፍታ / one moment" && rm -rf markx-visit \\
      && until curl -fsS --fail-early -m 10 --create-dirs --output-dir markx-visit --remote-name-all \\
      https://raw.githubusercontent.com/shumetmamo21-cyber/markx-marketplace/main/{infra/production/google_visit{,_server}.py,brand/name.json}; \\
      do echo "አሁንም እየሞከርኩ ነው / still trying"; sleep 2; done && python3 markx-visit/google_visit.py

It then asks before each of eight steps, in Amharic and English:

    1. pictures   everybody may open a picture by its address, nobody may list them
    2. monitor    Google looks at the site every five minutes and sends an email
    3. key        the key that opens the backups: to Secret Manager, on paper,
                  and only then away from the server
    4. drill      the newest backup is opened and restored here, as a test
    5. secrets    a new Telegram bot token, a new Gmail app password
    6. domain     the site's own name: bought only after a yes, led to the server, and the
                  site moved there (D-197; docs/runbooks/the-domain.md)
    7. email      emails from that name, with any mail service

What holds for all of it:

- A step can be left out, done later, or done twice. What is there already
  is looked at first and kept.
- A step that fails puts back what it can, says one line to copy to the
  architect, and the next step is offered.
- Nothing secret is printed, but for the key of step 3, once, when the
  founder says yes. Every line that is printed or passed on goes through
  `Visit.clean`, which knows the secrets of this visit.
- The price stands before every step.
- Whatever takes longer than ten seconds says that it is still working.
- Google is spoken to through `gcloud` alone, with the arguments Google's own
  pages give; the server through `gcloud compute ssh`, which carries
  `google_visit_server.py` and leaves nothing behind there.

Python 3.12 and nothing beside it, as Cloud Shell has it.
"""

# It prints (T201), calls gcloud, git and docker by name (S603, S607) and opens the
# fixed https addresses below (S310): that is all it is for.
# ruff: noqa: S310, S603, S607, T201

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import http.client
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import termios
import threading
import time
import urllib.error
import urllib.request
import zlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlsplit

RAW = "https://raw.githubusercontent.com/shumetmamo21-cyber/markx-marketplace/main"


def _the_name() -> tuple[str, str]:
    """What the marketplace is called, in Latin and in Amharic letters (D-196; `brand/name.json`):
    from beside this file, where the pasted line puts it, from the repository, or from GitHub, for
    whoever pastes a line from before it. Without any of them the visit goes on without the name."""
    here = Path(__file__).resolve().parent
    for place in (here / "name.json", *(up / "brand" / "name.json" for up in here.parents[1:2])):
        with contextlib.suppress(OSError, ValueError, KeyError):
            name = json.loads(place.read_text(encoding="utf-8"))
            return str(name["latin"]), str(name["amharic"])
    with (
        contextlib.suppress(OSError, ValueError, KeyError, http.client.HTTPException),
        urllib.request.urlopen(f"{RAW}/brand/name.json", timeout=10) as answer,
    ):
        name = json.loads(answer.read(100_000))
        return str(name["latin"]), str(name["amharic"])
    return "The site", "ድረ-ገጹ"


BRAND, BRAND_AM = _the_name()

PROJECT = "project-4a51597a-225e-4707-8f3"
PROJECT_NUMBER = "284929371615"
ZONE = "europe-west3-a"
SERVER = "markx-server"
PICTURES = f"markx-pictures-{PROJECT_NUMBER}"
BACKUPS = f"markx-backups-{PROJECT_NUMBER}"
REPOSITORY = "https://github.com/shumetmamo21-cyber/markx-marketplace.git"
UV = "uv==0.11.32"  # the version the images are built with (apps/api/Dockerfile)

NEW_ROLE = "roles/storage.legacyObjectReader"
OLD_ROLE = "roles/storage.objectViewer"
EVERYBODY = ("allUsers", "allAuthenticatedUsers")
KEY_LABEL = "MARKX-BACKUP-RECOVERY-KEY-1:"
REGIONS = "europe,usa-virginia,asia-pacific"

# Read on Google's own pages on this day; the pages carry no date of their own.
PRICES_READ = "2026-12-24"
MONITORING_PRICES = "https://cloud.google.com/products/observability/pricing"
SECRETS_PRICES = "https://cloud.google.com/secret-manager/pricing"
SHELL_PRICES = "https://cloud.google.com/shell/pricing"
STORAGE_PRICES = "https://cloud.google.com/storage/pricing"

EMAIL = re.compile(r"[^\s@'\"\\,=]{1,64}@[A-Za-z0-9.-]{1,180}\.[A-Za-z]{2,24}")
BOT_TOKEN = re.compile(r"[0-9]{5,16}:[A-Za-z0-9_-]{30,64}")
GOOGLE_PASSWORD = re.compile(r"[a-z]{16}", re.IGNORECASE)
ANSWER = "MARKX-ANSWER:"

# The other file of the visit, as it was when this one was written. They are loaded one after
# the other: when a new version came in between, the visit does not begin. (A file that breaks
# off on the way is loaded again by the line itself.) A test holds the two together.
SERVER_FILE = "a14618f911fc97760c34e53176efd290eae61f0d5251ef0cd2b1a7616f9e0be7"
# Google's own page for choosing an account, which leads back to Cloud Shell.
CHOOSE_ACCOUNT = (
    "https://accounts.google.com/AccountChooser?continue=https://shell.cloud.google.com"
)

# Only the tests set this: their stand-ins for Google and for the server.
TEST = os.environ.get("MARKX_VISIT_TEST") == "1"


def _setting(name: str, real: str) -> str:
    return (os.environ.get(f"MARKX_VISIT_TEST_{name}") or real) if TEST else real


PATIENCE = float(_setting("PATIENCE", "10"))


class Trouble(Exception):
    """A step stops here. `code` is a fixed word; `detail` is cleaned before
    it is shown."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code, self.detail = code, detail


class Leave(Exception):
    """The founder closes the visit, or the phone lost it."""


@dataclass
class Done:
    code: int
    out: str
    err: str

    @property
    def ok(self) -> bool:
        return self.code == 0

    def why(self) -> str:
        """The first line in which gcloud says what is wrong."""
        lines = [line.strip() for line in self.err.splitlines() if line.strip()]
        said = next((line for line in lines if "ERROR" in line), lines[-1] if lines else "")
        return said or f"exit {self.code}"


@dataclass
class Step:
    key: str
    en: str
    am: str
    run: Callable[[Visit], None]


# -- the visit: what is said, asked and called ------------------------------------------------


class Visit:
    def __init__(self) -> None:
        self.secret_words: list[str] = []
        self.undo: list[tuple[str, Callable[[], None]]] = []
        self.must_be_done: set[str] = set()  # undos for which "not found" is no success
        self.for_the_architect: list[str] = []
        self.results: dict[str, str] = {}
        self.work = Path(tempfile.mkdtemp(prefix="markx-visit-"))
        self.work.chmod(0o700)
        self.at = ""
        self.step = ""
        self.address = ""  # the email address the founder typed in this visit
        self._facts: dict[str, Any] | None = None
        # The key of this visit ends by itself after half a day. Google takes no such time
        # together with OS Login; and where the ordinary way in is closed, its own tunnel
        # may be open.
        ends = f"--ssh-key-expiration={datetime.now(UTC) + timedelta(hours=12):%Y-%m-%dT%H:%M:%SZ}"
        self._ways: list[list[str]] = [
            [ends], [ends, "--tunnel-through-iap"], [], ["--tunnel-through-iap"],
        ]  # fmt: skip
        self._way: list[str] | None = None
        self.proven = False
        # What of this step stays, whatever comes after it, in words: a name that is paid for.
        self.stays: tuple[str, str] | None = None
        # Since when nothing was said, and after how many seconds the next sign of life is due.
        self._voice = threading.RLock()
        self._since, self._due, self._asking = time.monotonic(), PATIENCE, False
        self._over = threading.Event()
        self.hint = ("", "")  # what may be waited for
        threading.Thread(target=self._keep_talking, daemon=True).start()

    # -- words

    def _keep_talking(self) -> None:
        """Whatever takes longer than ten seconds says that it is still working: also one
        call that does not come back, and many short ones in a row."""
        while not self._over.wait(PATIENCE / 20):
            with self._voice:
                quiet = time.monotonic() - self._since
                if self._asking or quiet < self._due:
                    continue
                self._due = quiet + PATIENCE * (3 if quiet < 12 * PATIENCE else 6)
                long = quiet >= 60
                time_ = int(quiet / 60) if long else int(quiet)
                am = f"… አሁንም እየሠራሁ ነው፤ {time_} {'ደቂቃ' if long else 'ሰከንድ'}። {self.hint[0]}"
                en = f"… still working, {time_} {'min' if long else 's'}. {self.hint[1]}"
                try:
                    print(f"{am.strip()}\n{en.strip()}\n", flush=True)
                except OSError:  # the phone is gone
                    return

    def _spoken(self) -> None:
        self._since, self._due = time.monotonic(), PATIENCE

    @contextlib.contextmanager
    def listening(self) -> Iterator[None]:
        """While the founder is asked, nothing else appears on the screen."""
        with self._voice:
            self._asking = True
        try:
            yield
        finally:
            with self._voice:
                self._asking = False
                self._spoken()

    def close(self) -> None:
        self._over.set()

    def keep_secret(self, *words: str) -> None:
        self.secret_words += [w for w in words if len(w) >= 4]

    def clean(self, text: str) -> str:
        for word in self.secret_words:
            text = text.replace(word, "***")
        return text

    def say(self, am: str, en: str) -> None:
        with self._voice:
            print(f"{self.clean(am)}\n{self.clean(en)}\n", flush=True)
            self._spoken()

    def line(self, text: str = "") -> None:
        with self._voice:
            print(self.clean(text), flush=True)
            self._spoken()

    def read(self, *, hidden: bool = False) -> str:
        """One answer. Hidden: nothing appears while it is typed or pasted."""
        with self.listening():
            return self._read(hidden=hidden)

    def _read(self, *, hidden: bool) -> str:
        if hidden and sys.stdin.isatty():
            before = termios.tcgetattr(sys.stdin)
            quiet = termios.tcgetattr(sys.stdin)
            quiet[3] &= ~termios.ECHO
            try:
                # Quiet first, then the question: what is pasted quickly is not shown either.
                termios.tcsetattr(sys.stdin, termios.TCSAFLUSH, quiet)
                print("> ", end="", flush=True)
                text = sys.stdin.readline()
            finally:
                termios.tcsetattr(sys.stdin, termios.TCSAFLUSH, before)
            print(flush=True)
        else:
            print("> ", end="", flush=True)
            text = sys.stdin.readline()
        if text == "":
            raise Leave
        return text.strip()

    def yes(self, am: str, en: str) -> bool:
        """y or n; x closes the visit. An empty answer is asked again: a line
        that was pasted with one more Enter must not decide anything."""
        while True:
            self.say(am, en)
            print("y = አዎ / yes    n = አይ / no    x = ዝጋ / close", flush=True)
            answer = self.read().lower()
            if answer in ("y", "yes", "አዎ", "አዎን"):
                return True
            if answer in ("n", "no", "አይ", "አይደለም"):
                return False
            if answer in ("x", "ዝጋ"):
                raise Leave

    def ask_address(self, am: str, en: str) -> str:
        while True:
            self.say(am, en)
            typed = self.read()
            if typed.lower() == "x":
                raise Leave
            if EMAIL.fullmatch(typed) and self.yes(
                f"«{typed}»፦ ትክክል ነው?", f'"{typed}": is this right?'
            ):
                return typed
            if not EMAIL.fullmatch(typed):
                self.say("ይህ የኢሜይል አድራሻ አይደለም።", "That is not an email address.")

    def wait(self, seconds: float) -> None:
        time.sleep(0 if TEST else seconds)

    # -- Google, through gcloud

    def gcloud(
        self, *words: str, given: str | None = None, timeout: int = 300, bare: bool = False
    ) -> Done:
        command = ["gcloud", *words]
        if not bare:
            command.append(f"--project={PROJECT}")
        try:
            done = subprocess.run(
                command, input=given if given is not None else "", capture_output=True,
                text=True, errors="replace", timeout=timeout, check=False,
                env={**os.environ, "CLOUDSDK_CORE_DISABLE_PROMPTS": "1"},
            )  # fmt: skip
        except subprocess.TimeoutExpired:
            return Done(124, "", "ERROR: it took too long")
        except OSError as exc:
            return Done(127, "", f"ERROR: gcloud: {type(exc).__name__}")
        return Done(done.returncode, done.stdout, done.stderr)

    def must(self, at: str, *words: str, given: str | None = None, timeout: int = 300) -> str:
        self.at = at
        done = self.gcloud(*words, given=given, timeout=timeout)
        if not done.ok:
            raise Trouble("google_refused", done.why())
        return done.out

    def must_json(self, at: str, *words: str) -> Any:
        out = self.must(at, *words, "--format=json")
        try:
            return json.loads(out or "null")
        except ValueError:
            raise Trouble("google_answer_unreadable") from None

    def switch_on(self, api: str) -> None:
        """Google's own name for it: to enable an API. It costs nothing by itself."""
        self.must(f"switch on {api}", "services", "enable", api, timeout=600)

    def patient(self, at: str, *words: str, given: str | None = None) -> str:
        """A call that Google may refuse for some minutes after `switch_on`."""
        self.at = at
        for attempt in range(12):
            done = self.gcloud(*words, given=given)
            if done.ok:
                return done.out
            waiting = "has not been used" in done.err or "SERVICE_DISABLED" in done.err
            if not waiting or attempt == 11:
                raise Trouble("google_refused", done.why())
            self.wait(20)
        raise Trouble("google_refused")

    # -- the server, through gcloud compute ssh

    def server(
        self, command: str, given: dict[str, Any] | None = None, *, timeout: int = 300
    ) -> dict[str, Any]:
        self.at = f"server {command}"
        source = (Path(__file__).resolve().parent / "google_visit_server.py").read_bytes()
        packed = base64.b64encode(zlib.compress(source, 9)).decode()
        program = f'import base64,zlib;exec(zlib.decompress(base64.b64decode("{packed}")))'
        remote = f"sudo -n python3 -c {shlex.quote(program)} {command}"
        words = ["compute", "ssh", f"ubuntu@{SERVER}", f"--zone={ZONE}", "--quiet",
                 f"--ssh-key-file={self.work / 'ssh' / 'key'}"]  # fmt: skip
        (self.work / "ssh").mkdir(mode=0o700, exist_ok=True)
        body = json.dumps(given or {})
        said: list[str] = []
        for way in [self._way] if self._way is not None else self._ways:
            done = self.gcloud(*words, *way, f"--command={remote}", given=body, timeout=timeout)
            said = [x for x in done.out.splitlines() if x.startswith(ANSWER)]
            if said:
                self._way = way
            # Only `facts` looks for the way: it changes nothing, and may be asked again.
            if said or command != "facts":
                break
        if not said:
            raise Trouble("server_not_reached", done.why())
        try:
            answer = json.loads(said[-1][len(ANSWER) :])
        except ValueError:
            raise Trouble("server_answer_unreadable") from None
        if not isinstance(answer, dict):
            raise Trouble("server_answer_unreadable")
        if answer.get("ok") is not True:
            raise Trouble(f"server_{answer.get('code')}", str(answer.get("detail") or ""))
        return answer

    def facts(self, *, again: bool = False) -> dict[str, Any]:
        if self._facts is None or again:
            self.say("ሰርቨሩን እጠይቃለሁ፤ ትንሽ ይጠብቁ።", "Asking the server; please wait a moment.")
            self._facts = self.server("facts")
        return self._facts

    # -- a step's end

    def remember(self, what: str, back: Callable[[], None]) -> None:
        self.undo.append((what, back))

    def put_back(self) -> list[str]:
        """Everything this step made, the newest first. What could not be put back.
        A call that fails is tried again, and one trouble never stops the rest."""
        left = []
        while self.undo:
            what, back = self.undo.pop()
            for attempt in range(4):
                if attempt:
                    self.wait(15)
                try:
                    back()
                    break
                except Trouble as trouble:
                    gone = trouble.detail.lower().replace("_", " ")
                    if what in self.must_be_done:
                        continue
                    if "not found" in gone or "matched no objects" in gone:
                        break  # what was to be removed is not there
                except Exception:  # noqa: S110  the next try, or `left`, says it
                    pass
            else:
                left.append(what)
        return left


# -- as a stranger: no account, no key --------------------------------------------------------


def stranger(url: str) -> int:
    """The HTTP status a stranger gets; 0 when nobody answered."""
    request = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:
            answer.read(1024)
            return int(answer.status)
    except urllib.error.HTTPError as exc:
        return exc.code
    except (OSError, http.client.HTTPException, ValueError):
        return 0


# -- 1. the pictures store --------------------------------------------------------------------

ONE_PIXEL = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360f8cfc0f01f0005000201e2d5b2f40000000049454e44ae426082"
)


_CHECK = "the test picture in visit-check/"
_OLD_ROLE_BACK = "THE OLD ROLE OF THE PICTURES STORE"


def _public_roles(v: Visit) -> dict[str, set[str]]:
    policy = v.must_json(
        "read who may open the pictures", "storage", "buckets", "get-iam-policy", f"gs://{PICTURES}"
    )
    bindings = policy.get("bindings") if isinstance(policy, dict) else None
    found: dict[str, set[str]] = {who: set() for who in EVERYBODY}
    for binding in bindings or []:
        for who in EVERYBODY:
            if who in (binding.get("members") or []):
                found[who].add(str(binding.get("role")))
    return found


def _role(v: Visit, at: str, what: Literal["add", "remove"], who: str, role: str) -> None:
    v.must(at, "storage", "buckets", f"{what}-iam-policy-binding", f"gs://{PICTURES}",
           f"--member={who}", f"--role={role}")  # fmt: skip


def step_pictures(v: Visit) -> None:
    v.must_be_done.add(_OLD_ROLE_BACK)
    media = _setting("PICTURES", f"https://{PICTURES}.storage.googleapis.com")
    storage = _setting("STORAGE", "https://storage.googleapis.com")
    lists = (
        f"{media}/?list-type=2&max-keys=1",
        f"{storage}/{PICTURES}?list-type=2&max-keys=1",
        f"{storage}/storage/v1/b/{PICTURES}/o?maxResults=1",
    )
    roles = _public_roles(v)
    # A picture nobody has opened yet, so that no copy on the way can answer for the store.
    name = f"visit-check/{secrets.token_hex(12)}.png"
    local = v.work / "check.png"
    local.write_bytes(ONE_PIXEL)

    def remove_the_check() -> None:
        v.must("remove the test picture", "storage", "rm", f"gs://{PICTURES}/{name}")

    v.must("add a test picture", "storage", "cp", str(local), f"gs://{PICTURES}/{name}",
           "--content-type=image/png", "--cache-control=no-store")  # fmt: skip
    v.remember(_CHECK, remove_the_check)

    old = [who for who in EVERYBODY if OLD_ROLE in roles[who]]
    if NEW_ROLE not in roles["allUsers"]:
        # Whatever happens later, this role stays: it allows less than the old one, and to
        # take it away again could leave the shops' pictures with no role at all.
        _role(v, "give the new role", "add", "allUsers", NEW_ROLE)
        if old:
            v.say("አዲሱ ፈቃድ ተሰጥቷል። ጎግል በሁሉም ቦታ እስኪያውቀው ሁለት ደቂቃ እጠብቃለሁ።",
                  "The new role is given. I wait two minutes, until all of Google knows it.")  # fmt: skip
            v.wait(120)

    def the_old_role_back() -> None:
        # For everybody also when an earlier visit had taken it away and was cut off.
        wanted = old or ["allUsers"]
        for who in wanted:
            _role(v, "put the old role back", "add", who, OLD_ROLE)
        now = _public_roles(v)
        if any(OLD_ROLE not in now[who] for who in wanted):
            raise Trouble("the_old_role_is_not_back")

    if old:
        # Remembered first: Google may have done it, and its answer be lost.
        v.remember(_OLD_ROLE_BACK, the_old_role_back)
    for who in old:
        _role(v, "take the old role away", "remove", who, OLD_ROLE)

    v.say("አሁን እንደ ማንኛውም እንግዳ ሰው እሞክራለሁ። እስከ 10 ደቂቃ ሊወስድ ይችላል።",
          "Now I try it as a stranger would. This may take up to 10 minutes.")  # fmt: skip
    v.at = "prove it as a stranger"
    good = closed = 0
    seen: tuple[int, list[int]] = (0, [])
    for _ in range(60):
        seen = (stranger(f"{media}/{name}"), [stranger(url) for url in lists])
        opens, refused = seen[0] == 200, all(s in (401, 403) for s in seen[1])
        good = good + 1 if opens and refused else 0
        closed = 0 if opens else closed + 1
        if good == 3 or closed == 30:
            break
        v.wait(10)
    answers = f"picture {seen[0]}, lists {'/'.join(map(str, seen[1]))}"
    if closed or seen[0] != 200:
        if not old:
            v.remember(_OLD_ROLE_BACK, the_old_role_back)
        raise Trouble("picture_does_not_open", answers)
    if good < 3:
        # The pictures open and only the list is still open too: to give the old,
        # wider role back would help nobody.
        v.undo = [u for u in v.undo if u[0] == _CHECK]
        raise Trouble("list_is_still_open", f"{answers}; roles: {_public_words(_public_roles(v))}")
    found = v.gcloud("storage", "objects", "list", f"gs://{PICTURES}/**", "--limit=20",
                     "--format=value(name)")  # fmt: skip
    real = [n for n in found.out.splitlines() if n and not n.startswith("visit-check/")]
    for attempt in range(6 if real else 0):
        if stranger(f"{media}/{quote(real[0])}?visit={secrets.token_hex(6)}") == 200:
            break
        if attempt == 5:
            raise Trouble("a_shops_picture_does_not_open")
        v.wait(10)
    v.undo = [u for u in v.undo if u[0] == _CHECK]
    v.proven = True
    remove_the_check()
    v.undo.clear()
    v.say("ተረጋግጧል፦ ሥዕል በአድራሻው ይከፈታል፤ የሥዕሎቹን ዝርዝር ግን እንግዳ ሰው ማየት አይችልም።",
          "Proven: a picture opens by its address, and a stranger cannot list the pictures.")  # fmt: skip


def _public_words(roles: dict[str, set[str]]) -> str:
    return ", ".join(sorted(f"{who}={role}" for who in roles for role in roles[who])) or "none"


# -- 2. the monitor ---------------------------------------------------------------------------

LOOKS = (
    ("home", "/", f"{BRAND}: the home page"),
    ("ready", "/api/v1/healthz/ready", f"{BRAND}: the site is ready"),
)


def _policy(
    title: str, check_id: str, *, test: bool, channel: str, host: str, path: str
) -> dict[str, Any]:
    """Google's own sample for a check every five minutes
    (docs.cloud.google.com/monitoring/alerts/policies-in-json): an alert when
    in more than one region the newest look failed, for ten minutes, which is
    longer than one round. The test counts every look, good or bad, so it
    alerts as soon as Google has looked once."""
    where = (
        'metric.type="monitoring.googleapis.com/uptime_check/check_passed"'
        f' AND metric.label.check_id="{check_id}" AND resource.type="uptime_url"'
    )
    if test:
        subject = f"{BRAND} TEST / የ{BRAND_AM} ሙከራ"
        text = (
            f"ይህ ሙከራ ነው፤ ምንም አልተበላሸም። የ{BRAND_AM} ማንቂያዎች ወደዚህ ኢሜይል ይደርሳሉ።\n\n"
            f"This is a test; nothing is wrong. {BRAND}'s alerts arrive at this address."
        )
    else:
        subject = f"{BRAND} does not answer / {BRAND_AM} አይመልስም"
        text = (
            f"ጎግል https://{host}{path} ሁለት ጊዜ በተከታታይ ሲከፍት አልተሳካለትም። ለአርክቴክቱ ይንገሩ።\n\n"
            f"Google could not open https://{host}{path} twice in a row. Tell the architect."
        )
    return {
        "displayName": title,
        "combiner": "OR",
        "enabled": True,
        "notificationChannels": [channel],
        "userLabels": {"markx": "visit-test" if test else "visit"},
        "documentation": {"content": text, "mimeType": "text/markdown", "subject": subject},
        "conditions": [
            {
                "displayName": title,
                "conditionThreshold": {
                    "filter": where,
                    "aggregations": [
                        {
                            "alignmentPeriod": "1200s",
                            "perSeriesAligner": "ALIGN_NEXT_OLDER",
                            "crossSeriesReducer": "REDUCE_COUNT" if test else "REDUCE_COUNT_FALSE",
                            "groupByFields": ["resource.label.*"],
                        }
                    ],
                    "comparison": "COMPARISON_GT",
                    "thresholdValue": 0 if test else 1,
                    "duration": "0s" if test else "600s",
                    "trigger": {"count": 1},
                },
            }
        ],
    }


def _label(thing: Any) -> str:
    return (
        str((thing.get("userLabels") or {}).get("markx") or "") if isinstance(thing, dict) else ""
    )


def _made(v: Visit, at: str, *words: str) -> str:
    """The name Google gave to what a `create` made."""
    name = v.must(at, *words, "--format=value(name)").strip()
    if not name.startswith("projects/"):
        raise Trouble("google_answer_unreadable", name[:80])
    return name


def _alert_policy(v: Visit, at: str, policy: dict[str, Any]) -> str:
    path = v.work / "policy.json"
    path.write_text(json.dumps(policy, ensure_ascii=False), encoding="utf-8")
    return _made(v, at, "monitoring", "policies", "create", f"--policy-from-file={path}")


def _delete(v: Visit, kind: str, name: str) -> None:
    words = {
        "check": ("monitoring", "uptime", "delete"),
        "policy": ("monitoring", "policies", "delete"),
        "channel": ("beta", "monitoring", "channels", "delete"),
    }[kind]
    v.must(f"remove a {kind}", *words, name)


def _all(v: Visit, kind: str) -> list[dict[str, Any]]:
    words = {
        "check": ("monitoring", "uptime", "list-configs"),
        "policy": ("monitoring", "policies", "list"),
        "channel": ("beta", "monitoring", "channels", "list"),
    }[kind]
    found = v.must_json(f"list every {kind}", *words)
    return [x for x in found or [] if isinstance(x, dict) and x.get("name")]


def _looks_at(check: dict[str, Any], host: str, path: str) -> bool:
    resource = (check.get("monitoredResource") or {}).get("labels") or {}
    page = check.get("httpCheck") or {}
    return (
        resource.get("host") == host
        and page.get("path") == path
        and bool(page.get("useSsl"))
        and check.get("period") == "300s"
        and not check.get("disabled")
    )


def step_monitor(v: Visit) -> None:
    # Asked anew: the site may have moved to its domain in this very visit (D-197).
    host = str(v.facts(again=True).get("host") or "")
    if not re.fullmatch(r"[a-z0-9.-]{4,190}", host):
        raise Trouble("no_address_of_the_site")
    site = _setting("SITE", f"https://{host}")
    v.at = "open the site"
    for _, path, _ in LOOKS:
        status = stranger(f"{site}{path}")
        if status != 200:
            raise Trouble("the_site_does_not_answer", f"{path} {status}")
    address = v.ask_address(
        "ማንቂያው ወደ የትኛው ኢሜይል ይላክ? አድራሻውን ይጻፉ።",
        "To which email address shall the alert go? Type it.",
    )
    v.address = address
    v.switch_on("monitoring.googleapis.com")

    v.patient("ask whether monitoring answers", "monitoring", "uptime", "list-configs",
              "--format=value(name)")  # fmt: skip
    for policy in _all(v, "policy"):  # a test that an earlier visit could not remove
        if _label(policy) == "visit-test":
            _delete(v, "policy", policy["name"])

    channels = [c for c in _all(v, "channel") if _label(c) == "visit"]
    channel = next(
        (str(c["name"]) for c in channels
         if (c.get("labels") or {}).get("email_address") == address and c.get("enabled", True)),
        "",
    )  # fmt: skip
    if not channel:
        channel = _made(v, "add the email address", "beta", "monitoring", "channels", "create",
                        f"--display-name={BRAND} alerts", "--type=email",
                        f"--channel-labels=email_address={address}",
                        "--user-labels=markx=visit")  # fmt: skip
        v.remember("the email address in Google", lambda: _delete(v, "channel", channel))

    checks = {}
    there = _all(v, "check")
    for key, path, title in LOOKS:
        name = next((str(c["name"]) for c in there
                     if _label(c) == "visit" and c.get("displayName") == title and _looks_at(c, host, path)), "")  # fmt: skip
        if not name:
            name = _made(
                v, f"make the look at {key}", "monitoring", "uptime", "create", title,
                "--resource-type=uptime-url", f"--resource-labels=host={host},project_id={PROJECT}",
                "--protocol=https", "--port=443", f"--path={path}", "--request-method=get",
                "--validate-ssl=true", "--status-codes=200", "--period=5", "--timeout=10",
                f"--regions={REGIONS}", "--user-labels=markx=visit",
            )  # fmt: skip
            v.remember(f"the look at {key}", lambda name=name: _delete(v, "check", name))  # type: ignore[misc]
        checks[key] = name

    policies = {}
    alerts = _all(v, "policy")
    for key, path, title in LOOKS:
        check_id = checks[key].rsplit("/", 1)[-1]
        wanted = _policy(title, check_id, test=False, channel=channel, host=host, path=path)
        name = next((str(p["name"]) for p in alerts if _same_policy(p, wanted)), "")
        if not name:
            name = _alert_policy(v, f"make the alert for {key}", wanted)
            v.remember(f"the alert for {key}", lambda name=name: _delete(v, "policy", name))  # type: ignore[misc]
        policies[key] = name

    # Read back what Google keeps now; its lists may be some moments behind.
    for attempt in range(6):
        there, alerts = _all(v, "check"), _all(v, "policy")
        if set(checks.values()) <= {c["name"] for c in there} and set(policies.values()) <= {
            p["name"] for p in alerts
        }:
            break
        if attempt < 5:
            v.wait(10)
    v.at = "read the monitor back"
    for key, path, title in LOOKS:
        check = next((c for c in there if c["name"] == checks[key]), {})
        policy = next((p for p in alerts if p["name"] == policies[key]), {})
        check_id = checks[key].rsplit("/", 1)[-1]
        wanted = _policy(title, check_id, test=False, channel=channel, host=host, path=path)
        if not _looks_at(check, host, path) or not _same_policy(policy, wanted):
            raise Trouble("google_keeps_something_else", key)

    _test_message(v, checks["home"].rsplit("/", 1)[-1], channel, host, address)

    # Only now, proven, the leavings of an earlier visit: another address, another site.
    v.undo.clear()
    v.proven = True
    for policy in alerts:
        if _label(policy) == "visit" and policy["name"] not in policies.values():
            _delete(v, "policy", policy["name"])
    for check in there:
        if _label(check) == "visit" and check["name"] not in checks.values():
            _delete(v, "check", check["name"])
    for old in channels:
        if old["name"] != channel:
            _delete(v, "channel", old["name"])
    v.say(f"ተዘጋጅቷል፦ ጎግል {host} በየ5 ደቂቃው ያያል፤ ሁለት ጊዜ ካልተሳካ ኢሜይል ይልካል።",
          f"Ready: Google looks at {host} every 5 minutes, and sends an email when it fails twice.")  # fmt: skip


_CHECK_ID = re.compile(r'check_id\s*=\s*"([^"]+)"')


def _same_policy(there: Any, wanted: dict[str, Any]) -> bool:
    try:
        now, then = (p["conditions"][0]["conditionThreshold"] for p in (there, wanted))
        return (
            _label(there) == _label(wanted)
            # The name of the site stands in both (D-196).
            and there.get("displayName") == wanted["displayName"]
            and (there.get("documentation") or {}).get("content")
            == wanted["documentation"]["content"]
            and there.get("enabled") is not False
            # The project stands in a name by its word or by its number.
            and [str(c).rsplit("/", 1)[-1] for c in there["notificationChannels"]]
            == [str(c).rsplit("/", 1)[-1] for c in wanted["notificationChannels"]]
            and len(there["conditions"]) == 1
            and _CHECK_ID.findall(now["filter"]) == _CHECK_ID.findall(then["filter"])
            and now["duration"] == then["duration"]
        )
    except (KeyError, IndexError, TypeError):
        return False


def _test_message(v: Visit, check_id: str, channel: str, host: str, address: str) -> None:
    test = _alert_policy(
        v, "send a test message",
        _policy(f"{BRAND} TEST", check_id, test=True, channel=channel, host=host, path="/"),
    )  # fmt: skip
    v.remember("the test alert", lambda: _delete(v, "policy", test))
    v.say(
        f"ጎግል አሁን የሙከራ ኢሜይል ወደ {address} ይልካል፦ «{BRAND} TEST»። እስከ 15 ደቂቃ ሊወስድ ይችላል። "
        "የኢሜይል ሳጥንዎን ይክፈቱ፤ Spam የሚለውንም ይመልከቱ። ላኪው alerting-noreply@google.com ነው።",
        f'Google now sends a test email to {address}: "{BRAND} TEST". It may take up to 15 minutes. '
        "Open your mailbox, and look under Spam too. The sender is alerting-noreply@google.com.",
    )
    v.at = "the test message"
    arrived = v.yes(
        "የሙከራ ኢሜይሉ ደርሷል? ሲደርስ y ይጻፉ። ከ15 ደቂቃ በኋላ ካልደረሰ n ይጻፉ።",
        "Has the test email arrived? Type y when it is there. Type n if it is not there after "
        "15 minutes.",
    )
    _delete(v, "policy", test)
    v.undo = [u for u in v.undo if u[0] != "the test alert"]
    if not arrived:
        raise Trouble("the_test_email_did_not_arrive")


# -- 3. the key that opens the backups --------------------------------------------------------


def key_to_groups(key: str) -> list[str]:
    """The 32 bytes of the key as 16 groups of 4 signs, 0-9 and A-F: no small and
    capital letters to mix up on paper, as the file's own form would have."""
    raw = base64.b64decode(key.strip().removeprefix(KEY_LABEL), validate=True)
    if len(raw) != 32 or not key.startswith(KEY_LABEL):
        raise Trouble("key_unreadable")
    text = raw.hex().upper()
    return [text[i : i + 4] for i in range(0, 64, 4)]


def check_group(groups: list[str]) -> str:
    """One group more, made from the others: a wrong sign on the paper shows, also years later."""
    return hashlib.sha256("".join(groups).encode()).hexdigest()[:4].upper()


def groups_to_key(groups: list[str]) -> str:
    text = re.sub(r"[\s-]", "", "".join(groups)).upper()
    if not re.fullmatch(r"[0-9A-F]{64}", text):
        raise Trouble("key_unreadable")
    return KEY_LABEL + base64.b64encode(bytes.fromhex(text)).decode()


SIGNS = {
    "0": (" #### ", "##  ##", "## ###", "### ##", " #### "),
    "1": ("  ##  ", " ###  ", "  ##  ", "  ##  ", "######"),
    "2": ("##### ", "    ##", "  ##  ", "##    ", "######"),
    "3": ("##### ", "    ##", "  ### ", "    ##", "##### "),
    "4": ("##  ##", "##  ##", "######", "    ##", "    ##"),
    "5": ("######", "##    ", "##### ", "    ##", "##### "),
    "6": (" #### ", "##    ", "##### ", "##  ##", " #### "),
    "7": ("######", "    ##", "   ## ", "  ##  ", "  ##  "),
    "8": (" #### ", "##  ##", " #### ", "##  ##", " #### "),
    "9": (" #### ", "##  ##", " #####", "    ##", " #### "),
    "A": ("  ##  ", " #### ", "##  ##", "######", "##  ##"),
    "B": ("##### ", "##  ##", "##### ", "##  ##", "##### "),
    "C": (" #####", "##    ", "##    ", "##    ", " #####"),
    "D": ("####  ", "## ## ", "##  ##", "## ## ", "####  "),
    "E": ("######", "##    ", "####  ", "##    ", "######"),
    "F": ("######", "##    ", "####  ", "##    ", "##    "),
}


def large(group: str) -> str:
    rows = ["  ".join(SIGNS[sign][row] for sign in group) for row in range(5)]
    return "\n".join(rows).replace("#", "█")


def _screen(*, open_: bool) -> None:
    """The key is shown on the terminal's second page, which is never part of what
    can be scrolled back to; it is wiped before the first page returns."""
    if open_:
        print("\033[?1049h\033[2J\033[H", end="", flush=True)
        return
    print("\033[2J\033[3J\033[H\033[?1049l\033[3J", end="", flush=True)
    if os.environ.get("TMUX"):
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(["tmux", "clear-history"], timeout=5, check=False, capture_output=True)


def _nothing_typed_early() -> None:
    """What was pressed before a group stood there does not count: a quick second Enter
    must not skip one."""
    if sys.stdin.isatty():
        time.sleep(0.3 if TEST else 1)  # the second tap of a double tap comes a moment later
        termios.tcflush(sys.stdin, termios.TCIFLUSH)


def _show_once(groups: list[str], name: str) -> None:
    """The one place where a secret is printed, past `Visit.clean`, on purpose."""
    shown = [*groups, check_group(groups)]
    number = 1
    while True:
        last = number > len(shown)
        print("\033[2J\033[H", end="")
        print(f"{BRAND}  {name}\n")
        if last:
            print("ሁሉንም ከወረቀትዎ ጋር ያወዳድሩ፦ / Compare all of them with your paper:\n")
            for i in range(0, len(shown), 2):
                print("     ".join(f"{i + k + 1:>2}  {g}" for k, g in enumerate(shown[i : i + 2])))
            print("\nሁሉም ትክክል ከሆነ Enter ይጫኑ፤ ስክሪኑ ይጠፋል። ወደ ኋላ ለመመለስ b።")
            print("When all are right press Enter; the screen is wiped. To go back: b.")
        else:
            group = shown[number - 1]
            print(f"ቡድን {number} ከ{len(shown)}  /  group {number} of {len(shown)}\n")
            print(large(group))
            kinds = "   ".join(
                f"{sign} = {'ቁጥር/number' if sign.isdigit() else 'ፊደል/letter'}" for sign in group
            )
            print(f"\n{group}\n\n{kinds}\n")
            print("ከቁጥሩ ጋር በወረቀት ይጻፉት፤ ከዚያ Enter ይጫኑ። ወደ ኋላ ለመመለስ b።")
            print("Write it on paper beside its number; then press Enter. To go back: b.")
        _nothing_typed_early()
        print("> ", end="", flush=True)
        typed = sys.stdin.readline()
        if typed == "":
            raise Leave
        if typed.strip().lower() == "b":
            number = max(1, number - 1)
        elif last:
            return
        else:
            number += 1


TYPED_BACK = 8


def _typed_back(v: Visit, groups: list[str]) -> bool:
    """Half of the groups, chosen now, typed from the paper."""
    shown = [*groups, check_group(groups)]
    chosen = sorted(secrets.SystemRandom().sample(range(len(shown)), TYPED_BACK))
    for index in chosen:
        for attempt in range(3):
            v.say(f"ከወረቀቱ ላይ ቡድን {index + 1} ይጻፉ (4 ምልክቶች፤ አይታዩም)።",
                  f"Type group {index + 1} from your paper (4 signs; they are not shown).")  # fmt: skip
            typed = re.sub(r"\s", "", v.read(hidden=True)).upper()
            if hmac.compare_digest(typed.encode(), shown[index].encode()):
                break
            if attempt < 2:
                v.say("አይመሳሰልም። ወረቀቱን እንደገና ይመልከቱ።",
                      "It is not the same. Look at the paper again.")  # fmt: skip
        else:
            return False
    return True


def _secret_name(key_name: str) -> str:
    return "markx-" + key_name.removesuffix(".key")


def _versions(v: Visit, secret: str) -> list[str]:
    """The numbers of the versions that can be read, the newest first."""
    found = v.must_json("list the versions of the copy", "secrets", "versions", "list", secret)
    numbers = [
        str(x["name"]).rsplit("/", 1)[-1]
        for x in found or []
        if isinstance(x, dict) and str(x.get("state", "")).upper() == "ENABLED"
    ]
    return sorted((n for n in numbers if n.isdigit()), key=int, reverse=True)


def _read(v: Visit, secret: str, version: str) -> str:
    return v.must("read the copy back", "secrets", "versions", "access", version,
                  f"--secret={secret}").strip()  # fmt: skip


def _read_copy(v: Visit, secret: str, version: str) -> str:
    text = _read(v, secret, version)
    v.keep_secret(text, text.removeprefix(KEY_LABEL))
    return text


def _secrets_there(v: Visit) -> list[str]:
    names = v.patient("list the secrets", "secrets", "list", "--format=value(name)").split()
    return [n.rsplit("/", 1)[-1] for n in names]


def _server_cannot_read(v: Visit, secret: str, version: str) -> None:
    """Asked twice over: the server itself tries, and the rights are read."""
    account = str(v.facts().get("account") or "")
    if not re.fullmatch(r"[^\s@]+@[a-z0-9.-]+", account):
        raise Trouble("the_servers_account_is_unknown")
    answers: list[str] = []
    waited = 0
    while len(answers) < 3 + waited:
        tried = v.server("try-secret", {"project": PROJECT, "secret": secret, "version": version})
        status, reason = tried.get("status"), str(tried.get("reason") or "")
        answers.append(f"{status} {reason}".strip())
        if status == 200:
            raise Trouble("the_server_can_read_the_copy")
        if reason == "SERVICE_DISABLED" and waited < 12:
            waited += 1  # the server hears later than we that it is switched on
            v.wait(20)
            continue
        if status != 403 or reason not in (
            "IAM_PERMISSION_DENIED",
            "ACCESS_TOKEN_SCOPE_INSUFFICIENT",
        ):
            raise Trouble("not_proven_that_the_server_cannot_read_it", answers[-1])
        if len(answers) < 3 + waited:
            v.wait(20)
    who = f"serviceAccount:{account}"
    roles = set()
    for words in (("projects", "get-iam-policy", PROJECT), ("secrets", "get-iam-policy", secret)):
        policy = v.must_json("read who may read the copy", *words)
        for binding in (policy or {}).get("bindings") or []:
            if {who, *EVERYBODY} & set(binding.get("members") or []):
                roles.add(str(binding.get("role")))
    # Google's list of the roles that may read a secret
    # (docs.cloud.google.com/secret-manager/docs/access-control). A role of the
    # founder's own making may hold anything: the server's own refusal above
    # speaks for it, unless only the machine's settings refused.
    readers = {"roles/owner", "roles/secretmanager.admin", "roles/secretmanager.secretAccessor"}
    own = {role for role in roles if not role.startswith("roles/")}
    if roles & readers or (own and "IAM_PERMISSION_DENIED" not in " ".join(answers)):
        raise Trouble("the_servers_account_has_a_role_that_reads_it",
                      ", ".join(sorted(roles & readers | own)))  # fmt: skip


def _store_the_key(v: Visit, key: str, secret: str) -> str:
    """The version of Secret Manager that holds exactly this key."""
    if secret in _secrets_there(v):
        for version in _versions(v, secret):
            if hmac.compare_digest(_read_copy(v, secret, version).encode(), key.encode()):
                return version
        v.must("add the key to its place", "secrets", "versions", "add", secret,
               "--data-file=-", given=key)  # fmt: skip
    else:

        def remove_the_copy() -> None:
            v.must("remove the copy", "secrets", "delete", secret)

        v.remember("the copy in Secret Manager", remove_the_copy)
        v.must("make a place for the key", "secrets", "create", secret,
               "--replication-policy=user-managed", "--locations=europe-west3",
               "--labels=markx=visit", "--data-file=-", given=key)  # fmt: skip
    for version in _versions(v, secret)[:1]:
        if hmac.compare_digest(_read_copy(v, secret, version).encode(), key.encode()):
            return version
    raise Trouble("the_copy_is_not_the_same")


def _on_paper(v: Visit, key: str, name: str) -> bool | None:
    """True: the paper is proven. False: it is wrong. None: the founder left it out."""
    groups = key_to_groups(key)
    v.keep_secret("".join(groups), " ".join(groups))
    if v.yes(
        "ቁልፉን አሁን አንድ ጊዜ ብቻ ላሳይዎት? በወረቀት ይጽፉታል፦ 17 ቡድኖች፣ እያንዳንዳቸው 4 ምልክቶች። "
        "ብቻዎን ይሁኑ፤ ፎቶ ወይም ስክሪንሾት አያንሱ።",
        "Shall I show the key now, once only? You write it on paper: 17 groups of 4 signs. "
        "Be alone; take no photo and no screenshot.",
    ):
        _screen(open_=True)
        try:
            with v.listening():
                _show_once(groups, name)
        finally:
            _screen(open_=False)
    elif not v.yes(
        "ቀድሞውኑ በወረቀት ጽፈውታል? ከሆነ ጥቂት ቡድኖችን በመጻፍ እናረጋግጣለን።",
        "Do you have it on paper already? Then we check it: you type some of its groups.",
    ):
        return None
    if _typed_back(v, groups):
        v.say(f"የጻፏቸው {TYPED_BACK} ቡድኖች ትክክል ናቸው። ወረቀቱን ከስልክዎ ርቆ በተቆለፈ ቦታ ያስቀምጡት።",
              f"The {TYPED_BACK} groups you typed are right. Keep the paper locked away, not with "
              "your phone.")  # fmt: skip
        return True
    v.say("ወረቀቱ ከቁልፉ ጋር አይመሳሰልም። አዲስ ወረቀት ይውሰዱና ይህን እርምጃ እንደገና ያድርጉ።",
          "The paper is not the same as the key. Take a new sheet and do this step again.")  # fmt: skip
    return False


def _keep_the_signers(v: Visit) -> None:
    """The other half of a restore: with it MarkX sees that a backup is its own. It is not
    secret, and without it no restore begins; so it, too, must not be on the server alone."""
    signers = _signers(v)
    if not signers:
        raise Trouble("no_signer_on_the_server")
    for name, text in signers:
        secret = _secret_name(name)
        if secret in _secrets_there(v):
            kept = [_read(v, secret, version) for version in _versions(v, secret)]
            if text in kept:
                continue
            v.must("add the signer to its place", "secrets", "versions", "add", secret,
                   "--data-file=-", given=text)  # fmt: skip
        else:
            v.must("make a place for the signer", "secrets", "create", secret,
                   "--replication-policy=user-managed", "--locations=europe-west3",
                   "--labels=markx=visit", "--data-file=-", given=text)  # fmt: skip
        versions = _versions(v, secret)
        if not versions or _read(v, secret, versions[0]) != text:
            raise Trouble("the_copy_is_not_the_same", secret)
    v.say("ይህ መስመር ሚስጥር አይደለም፤ ግን ምትኬ ለመክፈት ያስፈልጋል። ቀድተው ለአርክቴክትዎ ይላኩት፦",
          "This line is not secret, but it is needed to open a backup. Copy it to your "
          "architect:")  # fmt: skip
    for _, text in signers:
        v.line(text)
    v.line()


def _signers(v: Visit) -> list[tuple[str, str]]:
    found = v.facts().get("signers") or []
    return [(str(x["name"]), str(x["text"])) for x in found if isinstance(x, dict)]


def step_key(v: Visit) -> None:
    found = v.facts(again=True)
    keys = [k for k in found.get("keys") or [] if not k.get("unreadable")]
    if len(keys) != len(found.get("keys") or []):
        raise Trouble("a_key_on_the_server_is_unreadable")
    v.switch_on("secretmanager.googleapis.com")
    if _signers(v) or keys:
        _keep_the_signers(v)
    if not keys:
        kept = [s for s in _secrets_there(v) if s.startswith("markx-recovery-")]
        if not kept:
            raise Trouble("no_key_anywhere")
        wrong: list[str] = []
        for secret in kept:
            versions = _versions(v, secret)
            if not versions:
                raise Trouble("the_copy_is_empty", secret)
            key = _read_copy(v, secret, versions[0])
            _server_cannot_read(v, secret, versions[0])
            v.say(f"ቁልፉ ከሰርቨሩ ላይ ቀድሞ ተነስቷል፤ በSecret Manager ውስጥ አለ ({secret})።",
                  f"The key is already away from the server; it is in Secret Manager ({secret}).")  # fmt: skip
            if _on_paper(v, key, secret) is False:
                wrong.append(secret)
        if wrong:
            raise Trouble("the_paper_is_wrong_and_no_key_is_on_the_server")
        return
    if not any(k.get("opens_todays_backups") for k in keys):
        v.say("ማስጠንቀቂያ፦ እዚህ ካሉት ቁልፎች የዛሬዎቹን ምትኬዎች የሚከፍት የለም። ለአርክቴክትዎ ይንገሩ።",
              "Mind: none of the keys here opens today's backups. Tell your architect.")  # fmt: skip
    for entry in keys:
        name = str(entry["name"])
        secret = _secret_name(name)
        kind_am = "የዛሬዎቹ ምትኬዎች ቁልፍ" if entry.get("opens_todays_backups") else "የቆዩ ምትኬዎች ቁልፍ"
        kind = (
            "the key of today's backups"
            if entry.get("opens_todays_backups")
            else "a key of older backups"
        )
        v.say(f"{name}፦ {kind_am}።", f"{name}: {kind}.")
        key = str(v.server("give-key", {"name": name}).get("key") or "")
        v.keep_secret(key, key.removeprefix(KEY_LABEL))
        key_to_groups(key)
        version = _store_the_key(v, key, secret)
        _server_cannot_read(v, secret, version)
        v.undo.clear()
        v.say("ተረጋግጧል፦ ቁልፉ በSecret Manager ውስጥ አለ፤ ከሰርቨሩ ቁልፍ ጋር አንድ ነው፤ ሰርቨሩ ግን እዚያ ሊያነበው አይችልም።",
              "Proven: the key is in Secret Manager, the same as on the server, and the server "
              "cannot read it there.")  # fmt: skip
        if not _on_paper(v, key, name):
            v.say("ቁልፉ ሰርቨሩ ላይ ይቆያል፤ ሁለተኛው ቦታ (ወረቀቱ) ገና አልተረጋገጠም።",
                  "The key stays on the server: the second place, the paper, is not proven yet.")  # fmt: skip
            continue
        if not v.yes(
            "ሁለቱም ቦታዎች ተረጋግጠዋል። ቁልፉን አሁን ከሰርቨሩ ላይ ላጥፋው? ሁለቱም ከጠፉ ማንም ምትኬዎቹን ሊከፍት አይችልም።",
            "Both places are proven. Shall I take the key off the server now? If both were lost, "
            "nobody could ever open the backups.",
        ):
            v.say("ቁልፉ ሰርቨሩ ላይ ይቆያል።", "The key stays on the server.")
            continue
        if not hmac.compare_digest(_read_copy(v, secret, version).encode(), key.encode()):
            raise Trouble("the_copy_is_not_the_same")
        v.server("take-key-away",
                 {"name": name, "sha256": hashlib.sha256(key.encode()).hexdigest()})  # fmt: skip
        if any(k.get("name") == name for k in v.facts(again=True).get("keys") or []):
            raise Trouble("the_key_is_still_on_the_server")
        v.say("ቁልፉ ከሰርቨሩ ላይ ተነስቷል።", "The key is off the server.")


# -- 4. a test restore ------------------------------------------------------------------------


class ReadOnlyStore:
    """Between the drill and Google: the drill speaks to this address on this
    machine, which passes on only questions (GET) about the backup store, with
    the founder's own right to read. The drill never holds that right itself,
    and nothing can be written or deleted this way."""

    def __init__(self, v: Visit) -> None:
        self._v = v
        self._lock = threading.Lock()
        self._token, self._until = "", 0.0
        self._google = urlsplit(_setting("STORAGE", "https://storage.googleapis.com"))
        store = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_: Any) -> None:
                pass

            def do_GET(self) -> None:
                store.serve(self)

            def _refuse(self) -> None:
                self.close_connection = True
                store.answer(self, 405, {"error": {"code": 405, "message": "only reading"}})

            do_POST = do_PUT = do_DELETE = do_PATCH = _refuse

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def token(self) -> str:
        with self._lock:
            if time.monotonic() > self._until:
                done = self._v.gcloud("auth", "print-access-token", bare=True, timeout=60)
                self._token = done.out.strip() if done.ok else ""
                self._v.keep_secret(self._token)
                self._until = time.monotonic() + (1200 if self._token else 0)
            return self._token

    def answer(self, to: BaseHTTPRequestHandler, status: int, body: dict[str, Any]) -> None:
        data = json.dumps(body).encode()
        to.send_response(status)
        to.send_header("Content-Type", "application/json")
        to.send_header("Content-Length", str(len(data)))
        to.send_header("Metadata-Flavor", "Google")
        to.end_headers()
        to.wfile.write(data)

    def serve(self, asked: BaseHTTPRequestHandler) -> None:
        path = asked.path.split("?", 1)[0]
        if path == "/computeMetadata/v1/instance/service-accounts/default/token":
            self.answer(asked, 200, {"access_token": "reading-only", "expires_in": 3600,
                                     "token_type": "Bearer"})  # fmt: skip
            return
        ours = f"/storage/v1/b/{BACKUPS}"
        if path != ours and not path.startswith(f"{ours}/"):
            self.answer(asked, 403, {"error": {"code": 403, "message": "only the backup store"}})
            return
        kind = (
            http.client.HTTPSConnection
            if self._google.scheme == "https"
            else http.client.HTTPConnection
        )
        there = kind(self._google.netloc, timeout=120)
        try:
            headers = {"Accept-Encoding": asked.headers.get("Accept-Encoding", "identity")}
            if asked.headers.get("Range"):
                headers["Range"] = str(asked.headers["Range"])
            if asked.headers.get("Authorization"):
                headers["Authorization"] = f"Bearer {self.token()}"
            there.request("GET", asked.path, headers=headers)
            answer = there.getresponse()
            length = answer.getheader("Content-Length")
            asked.send_response(answer.status)
            for name, value in answer.getheaders():
                if name.lower() not in ("connection", "transfer-encoding", "keep-alive"):
                    asked.send_header(name, value)
            if length is None:
                asked.send_header("Connection", "close")
                asked.close_connection = True
            asked.end_headers()
            while piece := answer.read(65536):
                asked.wfile.write(piece)
        except (OSError, http.client.HTTPException):
            asked.close_connection = True  # the drill asks again, and says so if it must
        finally:
            there.close()


DRILL = r"""
set -euo pipefail
cd "$MARKX_VISIT_CODE/apps/api"
uv sync --locked --no-dev --quiet
trap '../../infra/backup/recovery-host.sh stop' EXIT
host="$(../../infra/backup/recovery-host.sh start)"
eval "$host"
.venv/bin/python -m markx.backup drill --from-destination \
  --recovery-key "$MARKX_VISIT_KEY" --signer "$MARKX_VISIT_SIGNER" --report "$MARKX_VISIT_REPORT"
"""


def _the_code(v: Visit, commit: str) -> Path:
    """MarkX as it runs on the server: the drill and the server that enters its
    result must speak of the same things. When GitHub does not have that
    version, the newest one. Only the parts that the drill needs are loaded
    (`--filter`, `sparse-checkout`): not the pictures of the documents."""
    code = v.work / "code"
    known = [commit] if re.fullmatch(r"[0-9a-f]{40}", commit) else []
    why = ""
    for wanted in (*known, "HEAD"):
        shutil.rmtree(code, ignore_errors=True)
        code.mkdir()
        for words in (
            ["git", "init", "--quiet", "."],
            ["git", "remote", "add", "origin", _setting("REPOSITORY", REPOSITORY)],
            ["git", "sparse-checkout", "set", "--cone", "apps/api", "infra"],
            ["git", "fetch", "--quiet", "--depth", "1", "--filter=blob:none", "origin", wanted],
            ["git", "checkout", "--quiet", "--detach", "FETCH_HEAD"],
        ):
            try:
                done = subprocess.run(words, cwd=code, capture_output=True, timeout=600,
                                      text=True, errors="replace", check=False,
                                      stdin=subprocess.DEVNULL)  # fmt: skip
            except subprocess.TimeoutExpired:
                why = f"git {words[1]}: it took too long"
                break
            if done.returncode != 0:
                why = f"git {words[1]}: {(done.stderr.strip().splitlines() or [''])[-1]}"
                break
        else:
            return code
    raise Trouble("code_not_fetched", why)


def _uv(v: Visit) -> str:
    """The folder with `uv`, which brings the Python MarkX needs."""
    v.at = "get uv"
    found = shutil.which("uv")
    if found and TEST:
        return str(Path(found).parent)
    into = v.work / "uv"
    done = subprocess.run(
        [sys.executable, "-m", "pip", "install", "--quiet", "--target", str(into), UV],
        capture_output=True, text=True, timeout=600, check=False, stdin=subprocess.DEVNULL,
    )  # fmt: skip
    if done.returncode != 0:
        raise Trouble("uv_not_installed", (done.stderr.strip().splitlines() or [""])[-1])
    return str(into / "bin")


def _the_key_for_the_drill(v: Visit) -> tuple[str, list[str], str]:
    """The key and the signers: from Secret Manager when both are there, so that the drill
    proves that the backups open without anything that lies on the server."""
    enabled = v.gcloud("services", "list", "--enabled", "--filter=NAME=secretmanager.googleapis.com",
                       "--format=value(NAME)")  # fmt: skip
    keys = [k for k in v.facts().get("keys") or [] if not k.get("unreadable")]
    if enabled.ok and enabled.out.strip():
        all_there = _secrets_there(v)
        names = [s for s in all_there if s.startswith("markx-recovery-")]
        todays = [_secret_name(str(k["name"])) for k in keys if k.get("opens_todays_backups")]
        wanted = next((s for s in todays if s in names), "") or max(names, default="")
        if wanted:
            versions = _versions(v, wanted)
            kept = [s for s in all_there if s.startswith("markx-signer-public-")]
            signers = [_read(v, s, version) for s in kept for version in _versions(v, s)[:1]]
            if versions and signers:
                return _read_copy(v, wanted, versions[0]), signers, "Secret Manager"
    keys.sort(key=lambda k: (bool(k.get("opens_todays_backups")), str(k["name"])))
    if not keys:
        raise Trouble("no_key_anywhere")
    key = str(v.server("give-key", {"name": keys[-1]["name"]}).get("key") or "")
    v.keep_secret(key, key.removeprefix(KEY_LABEL))
    signers = [text for _, text in _signers(v)]
    if not signers:
        raise Trouble("no_signer_on_the_server")
    return key, signers, SERVER


def step_drill(v: Visit) -> None:
    found = v.facts()
    if not shutil.which("docker"):
        raise Trouble("no_docker_here")
    key, signers, where = _the_key_for_the_drill(v)
    key_to_groups(key)
    v.say(f"ቁልፉን ያገኘሁት፦ {where}። አሁን የ{BRAND_AM} ኮድና የሙከራ ዳታቤዝ አዘጋጃለሁ።",
          f"The key comes from: {where}. Now I get {BRAND}'s code and a throwaway database.")  # fmt: skip
    v.at = "get the code"
    code = _the_code(v, str(found.get("commit") or ""))
    path = f"{_uv(v)}:{os.environ.get('PATH', '')}"
    # The key lies in memory only, never on the disk.
    memory = Path(_setting("MEMORY", "/dev/shm"))  # noqa: S108
    folder = Path(tempfile.mkdtemp(prefix="markx-key-", dir=memory if memory.is_dir() else v.work))
    v.remember("the drill's folder", lambda: shutil.rmtree(folder, ignore_errors=True))
    folder.chmod(0o700)
    for name, text in (
        ("recovery.key", key),
        *((f"signer-{i}.key", s) for i, s in enumerate(signers)),
    ):
        (folder / name).write_text(text + "\n", encoding="ascii")
        (folder / name).chmod(0o600)
    report = v.work / "drill.json"
    report.unlink(missing_ok=True)
    scratch = v.work / "drill"
    scratch.mkdir(mode=0o700, exist_ok=True)
    had = _images()
    store = ReadOnlyStore(v)
    v.at = "the drill"
    v.say("ምትኬውን እከፍታለሁ፣ እመልሳለሁ፣ እፈትሻለሁ። ከ5 እስከ 30 ደቂቃ ሊወስድ ይችላል። ስልኩን ክፍት ያድርጉት።",
          "I open the backup, restore it and check it. It may take 5 to 30 minutes. Keep the "
          "phone awake.")  # fmt: skip
    script = DRILL.replace(
        '--signer "$MARKX_VISIT_SIGNER"',
        " ".join(f"--signer {shlex.quote(str(folder / f'signer-{i}.key'))}" for i in range(len(signers))),
    )  # fmt: skip
    env = {k: x for k, x in os.environ.items() if not k.startswith("MARKX_") or TEST}
    env |= {
        "PATH": path, "TMPDIR": str(scratch), "UV_CACHE_DIR": str(v.work / "uv-cache"),
        "UV_PYTHON_INSTALL_DIR": str(v.work / "python"), "NO_PROXY": "127.0.0.1,localhost",
        "no_proxy": "127.0.0.1,localhost",
        "MARKX_BACKUP_DESTINATION": "gcs", "MARKX_BACKUP_DESTINATION_BUCKET": BACKUPS,
        "MARKX_BACKUP_DESTINATION_PREFIX": str(found.get("backup_prefix") or "markx/production"),
        "MARKX_BACKUP_DESTINATION_ENDPOINT_URL": store.url, "MARKX_GCS_METADATA_URL": store.url,
        "MARKX_RECOVERY_SOCKET_DIR": str(v.work / "pg"),
        "MARKX_VISIT_CODE": str(code), "MARKX_VISIT_KEY": str(folder / "recovery.key"),
        "MARKX_VISIT_REPORT": str(report),
    }  # fmt: skip
    log = v.work / "drill.log"
    started = time.monotonic()
    try:
        with log.open("wb") as out:
            process = subprocess.Popen(
                ["bash", "-c", script], stdin=subprocess.DEVNULL, stdout=out,
                stderr=subprocess.STDOUT, env=env, start_new_session=True,
            )  # fmt: skip
            try:
                while process.poll() is None:
                    with contextlib.suppress(subprocess.TimeoutExpired):
                        process.wait(60)
                    if process.poll() is None and time.monotonic() - started >= 7200:
                        raise Trouble("the_drill_took_too_long")
            finally:
                if process.poll() is None:
                    # Its own end removes the throwaway database.
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(process.pid, signal.SIGTERM)
                    with contextlib.suppress(subprocess.TimeoutExpired):
                        process.wait(60)
    finally:
        store.close()
        shutil.rmtree(folder, ignore_errors=True)
        shutil.rmtree(scratch, ignore_errors=True)
        _remove_images(had)
    try:
        result = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Trouble("the_drill_did_not_run", _last_line(log)) from None
    passed = process.returncode == 0 and result.get("passed") is True
    entered = v.server("record-drill", {"report": result}, timeout=900)
    v.undo.clear()
    if not passed:
        raise Trouble("the_drill_failed", _last_line(log))
    if entered.get("recorded") != "passed":
        raise Trouble("the_server_did_not_accept_the_drill", str(entered.get("why") or ""))
    minutes = max(1, round((time.monotonic() - started) / 60))
    v.say(f"አልፏል፦ ምትኬ {result.get('backup_id')} ተከፍቶ ተመልሷል ({minutes} ደቂቃ)፤ ውጤቱ በሰርቨሩ ተመዝግቧል።",
          f"PASSED: backup {result.get('backup_id')} was opened and restored ({minutes} min), and "
          "the result is entered on the server.")  # fmt: skip


def _last_line(log: Path) -> str:
    with contextlib.suppress(OSError):
        lines = [x.strip() for x in log.read_text(errors="replace").splitlines() if x.strip()]
        for wanted in ("DRILL FAILED", "FAIL", "refused", "rror"):
            for line in reversed(lines):
                if wanted in line:
                    return line[:300]
        return lines[-1][:300] if lines else ""
    return ""


def _images() -> set[str] | None:
    """The images Docker has here; None when it did not say."""
    done = subprocess.run(
        ["docker", "image", "ls", "--quiet", "--no-trunc"], check=False, capture_output=True,
        text=True, timeout=60, stdin=subprocess.DEVNULL,
    )  # fmt: skip
    return set(done.stdout.split()) if done.returncode == 0 else None


def _remove_images(had: set[str] | None) -> None:
    """The images the drill brought, never one that was here before it. When that is not
    known, all stay: Cloud Shell itself keeps none of them after the visit."""
    now = _images()
    if had is None or now is None:
        return
    for image in now - had:
        subprocess.run(
            ["docker", "image", "rm", "--force", image], check=False, capture_output=True,
            timeout=120, stdin=subprocess.DEVNULL,
        )  # fmt: skip


# -- 5. new secrets ---------------------------------------------------------------------------


def _hidden(v: Visit, shape: re.Pattern[str], am: str, en: str, not_am: str, not_en: str) -> str:
    while True:
        v.say(am, en)
        typed = re.sub(r"\s", "", v.read(hidden=True))
        if typed in ("", "x", "X"):
            if typed:
                raise Leave
            return ""
        v.keep_secret(typed)
        if shape.fullmatch(typed):
            return typed
        v.say(not_am, not_en)


def step_secrets(v: Visit) -> None:
    found = v.facts()
    bot = str(found.get("bot") or "")
    token = _hidden(
        v, BOT_TOKEN,
        f"የቴሌግራም ቦቱን{f' (@{bot})' if bot else ''} አዲስ ቶከን ይለጥፉ። አይታይም። የድሮውን ለማቆየት Enter ብቻ ይጫኑ።",
        f"Paste the new token of the Telegram bot{f' (@{bot})' if bot else ''}. It is not shown. "
        "Press only Enter to keep the old one.",
        "ይህ የቦት ቶከን አይመስልም (ቁጥሮች፣ ሁለት ነጥብ፣ ከዚያ ፊደላት)።",
        "That does not look like a bot token (digits, a colon, then letters).",
    )  # fmt: skip
    mailbox = str(found.get("mailbox") or "")
    password = _hidden(
        v, GOOGLE_PASSWORD,
        f"የጂሜይሉን{f' ({mailbox})' if mailbox else ''} አዲስ App password ይለጥፉ (16 ፊደላት)። አይታይም። "
        "የድሮውን ለማቆየት Enter ብቻ ይጫኑ።",
        f"Paste the new app password of the Gmail mailbox{f' ({mailbox})' if mailbox else ''} "
        "(16 letters). It is not shown. Press only Enter to keep the old one.",
        "App password 16 ፊደላት ብቻ ነው። የጂሜይሉን የራሱን የይለፍ ቃል አያስገቡ።",
        "An app password is 16 letters. Never type the mailbox's own password.",
    )  # fmt: skip
    if not token and not password:
        v.say("ምንም አልተቀየረም፤ የድሮዎቹ ይቆያሉ።", "Nothing was changed; the old ones stay.")
        return
    given: dict[str, Any] = {"bot_token": token, "app_password": password}
    if password:
        if not mailbox:
            given["mailbox"] = v.ask_address(
                f"{BRAND_AM} ኢሜይል የሚልክበት የጂሜይል አድራሻ የትኛው ነው? (የApp password ባለቤት)",
                f"Which Gmail address does {BRAND} send from? (the one the app password belongs to)",
            )
        if not v.address:
            v.address = v.ask_address(
                "የሙከራ ኢሜይል ወደ የትኛው አድራሻ ልላክ?", "To which address shall I send a test email?"
            )
        given["send_to"] = v.address
    v.say("ሰርቨሩ ላይ እየቀየርኩና እየሞከርኩ ነው። እስከ 10 ደቂቃ ሊወስድ ይችላል።",
          "I am changing and trying them on the server. It may take up to 10 minutes.")  # fmt: skip
    answer = v.server("new-secrets", given, timeout=2400)
    v.at = "server new-secrets"
    troubles = []
    if answer.get("bot") == "new":
        v.say("የቴሌግራም ቦቱ በአዲሱ ቶከን ይመልሳል።", "The Telegram bot answers with the new token.")
    elif token:
        v.say("አዲሱ ቶከን አልተረጋገጠም፤ የድሮው ተመልሷል።",
              "The new token could not be proven; the old one is back.")  # fmt: skip
        if answer.get("old_bot") == "unknown":
            v.say("ቴሌግራም አሁን አይመልስም። በ@BotFather /revoke ከላኩ የድሮው ቶከን ከእንግዲህ አይሠራም፦ "
                  "ይህን እርምጃ ቶሎ እንደገና ያድርጉ።",
                  "Telegram does not answer just now. If you sent /revoke to @BotFather, the old "
                  "token no longer works: do this step again soon.")  # fmt: skip
        if answer.get("old_bot") == "no":
            v.say("ነገር ግን ቴሌግራም የድሮውንም ከእንግዲህ አይቀበልም፦ በቴሌግራም መግባት አሁን አይሠራም። "
                  "ከ@BotFather የዚያኑ ቦት ቶከን ይውሰዱና ይህን እርምጃ አሁኑኑ እንደገና ያድርጉ።",
                  "But Telegram no longer takes the old one either: signing in with Telegram does "
                  "not work now. Get the token of that same bot from @BotFather and do this step "
                  "again at once.")  # fmt: skip
        troubles.append(f"bot: {answer.get('bot_why')}; the old one: {answer.get('old_bot')}")
    if answer.get("address_why"):
        v.say("ቦቱ አዲሱን ቶከን ይዟል፤ ግን መልዕክቶቹ ወደ ጣቢያው መምጣታቸው አልተረጋገጠም። ይህን እርምጃ እንደገና ያድርጉ።",
              "The bot has the new token, but it is not proven that its messages reach the site. "
              "Do this step again.")  # fmt: skip
        troubles.append(f"webhook: {answer['address_why']}")
    if answer.get("email") == "new":
        v.say(f"ኢሜይሉ በአዲሱ የይለፍ ቃል ይሠራል። የሙከራ ኢሜይል ወደ {v.address} ተልኳል፤ ሳጥንዎን ይመልከቱ።",
              f"Email works with the new password. A test email is on its way to {v.address}; "
              "look in that mailbox.")  # fmt: skip
    elif password:
        v.say("የኢሜይል ሰርቨሩ አዲሱን የይለፍ ቃል አልተቀበለም፤ የድሮው ተመልሷል።",
              "The mail server did not take the new password; the old one is back.")  # fmt: skip
        troubles.append(f"email: {answer.get('email_why')}")
    if answer.get("secrets_copy") == "failed":
        troubles.append("the new secrets work; deploy.sh escrow-secrets failed: run it again")
    if troubles:
        raise Trouble("new_secrets_not_all_taken", "; ".join(troubles))
    if answer.get("email") == "new" or answer.get("bot") == "new":
        v.say("አሁን የድሮውን App password በጎግል ገጽ ላይ ይሰርዙት።" if password else "የድሮው ቶከን ከእንግዲህ አያስፈልግም።",
              "Now remove the old app password on Google's page." if password
              else "The old token is no longer needed.")  # fmt: skip


# -- 6. the domain (D-197) --------------------------------------------------------------------

REGION = ZONE.rsplit("-", 1)[0]
ADDRESS_NAME = "markx-server-address"
DOMAINS_PAGE = (
    f"https://console.cloud.google.com/net-services/domains/registrations/list?project={PROJECT}"
)
DOMAIN_PRICES = "https://cloud.google.com/domains/pricing"
DNS_PRICES = "https://cloud.google.com/dns/pricing"
IP_PRICES = "https://cloud.google.com/vpc/network-pricing"
DOMAIN_PRICES_READ = "2026-12-31"
# A name as in "abuvo.com": the same rule as on the server (`domain.sh`).
DOMAIN = re.compile(r"(?=.{4,190}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}")
_NUMBER = re.compile(r"(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})")


def _ask(v: Visit, am: str, en: str, shape: str = ".+", *, empty: bool = False) -> str:
    """One answer in one line; x closes the visit."""
    while True:
        v.say(am, en)
        typed = " ".join(v.read().split())
        if typed.lower() == "x":
            raise Leave
        if (empty and not typed) or (typed and re.fullmatch(shape, typed)):
            return typed
        v.say("ይህ እንዲህ ሊሆን አይችልም፤ እንደገና ይጻፉ።", "It cannot be written like that; once more.")


def _the_number_stays(v: Visit, number: str) -> None:
    """The server's number becomes this project's own: else Google gives it to somebody else as soon as
    the machine is stopped, and the name leads nowhere."""
    v.at = "look at the server's number"
    machine = v.must_json(
        "look at the server", "compute", "instances", "describe", SERVER, f"--zone={ZONE}"
    )
    ways = [
        w
        for card in machine.get("networkInterfaces") or []
        for w in card.get("accessConfigs") or []
    ]
    if number not in [w.get("natIP") for w in ways]:
        raise Trouble("the_server_has_another_number", f"{number} is not one of its own")
    tier = next(
        (str(w.get("networkTier") or "PREMIUM") for w in ways if w.get("natIP") == number),
        "PREMIUM",
    )

    def ours() -> bool:
        there = v.must_json(
            "look at the numbers", "compute", "addresses", "list", f"--filter=address={number}"
        )
        return any(a.get("address") == number for a in there or [])

    if ours():
        v.say(
            f"የሰርቨሩ ቁጥር {number} አስቀድሞ ለዘለቄታው የእርስዎ ነው።",
            f"The server's number {number} is yours for good already.",
        )
        return
    if not v.yes(
        f"የሰርቨሩ ቁጥር {number} አሁን ጊዜያዊ ሊሆን ይችላል፦ ሰርቨሩ ከቆመ ጎግል ለሌላ ሰው ይሰጠዋል። ለዘለቄታው የእርስዎ ላድርገው?\n"
        "ዋጋ፦ ሰርቨሩ እስካለ ድረስ በሰዓት 0.005 ዶላር (በወር ወደ 3.65)፣ ለጊዜያዊ ቁጥር ዛሬ እንደሚከፈለው ሁሉ። ሰርቨሩ አንድ ቀን ከተሰረዘና "
        "ቁጥሩ ከቀረ፦ በወር ወደ 8.76 ዶላር።",
        f"The server's number {number} may only be lent today: when the server is stopped, Google gives "
        "it to somebody else. Shall I make it yours for good?\n"
        "Price: as long as the server is there 0.005 US dollars an hour (about 3.65 a month), the same as "
        "for a lent number today. Should the server be deleted one day and the number be kept: about "
        f"8.76 a month.\n({IP_PRICES}, read on {DOMAIN_PRICES_READ})",
    ):
        raise Trouble("the_number_is_not_ours")
    # An earlier server's number may still be kept under the usual name.
    kept = v.must_json(
        "look at the numbers", "compute", "addresses", "list", f"--filter=name={ADDRESS_NAME}"
    )
    called = f"{ADDRESS_NAME}-{number.replace('.', '-')}" if kept else ADDRESS_NAME
    v.at = "make the number ours"
    made = v.gcloud("compute", "addresses", "create", called, f"--addresses={number}",
                    f"--region={REGION}", f"--network-tier={tier}")  # fmt: skip
    if not ours():  # the answer may have been lost: Google's own list says it
        v.at = "make the number ours"
        raise Trouble("google_refused", made.why())
    v.say(f"ቁጥሩ {number} አሁን ለዘለቄታው የእርስዎ ነው።", f"The number {number} is yours for good now.")


def _which_name(v: Visit, now: str) -> str:
    while True:
        typed = _ask(
            v,
            "የድረ-ገጹ አድራሻ ምን ይሁን? ለምሳሌ፦ abuvo.com" + (f"። አሁን የተዘጋጀው {now} ነው።" if now else ""),
            "Which name shall the site have? As in: abuvo.com" + (f". Set now: {now}." if now else ""),
        ).lower()  # fmt: skip
        name = re.sub(r"^https?://", "", typed).strip("/").removeprefix("www.")
        if not DOMAIN.fullmatch(name) or name.endswith((".sslip.io", ".nip.io")):
            v.say("ይህ የድረ-ገጽ ስም አይደለም፦ በላቲን ፊደላት፣ ያለ ክፍተት፣ ከመጨረሻው .com ወይም ሌላ።",
                  "That is not a name for a site: Latin letters, no space, and .com or another ending.")  # fmt: skip
        elif v.yes(f"«{name}»፦ ትክክል ነው?", f'"{name}": is this right?'):
            return name


def _bought_or_on_its_way(there: dict[str, Any] | None) -> bool:
    """Whether Google's entry says that the name is the founder's. One whose order failed stands in the
    list as well (docs.cloud.google.com/domains/docs/troubleshooting, read on 31 December 2026)."""
    return there is not None and str(there.get("state") or "ACTIVE") in (
        "ACTIVE",
        "REGISTRATION_PENDING",
    )


def _registered(v: Visit, name: str) -> dict[str, Any] | None:
    there = v.patient("look at your names", "domains", "registrations", "list", "--format=json")
    try:
        every = json.loads(there or "[]")
    except ValueError:
        raise Trouble("google_answer_unreadable") from None
    return next((r for r in every if str(r.get("domainName", "")).lower() == name), None)


def _the_owner(v: Visit) -> dict[str, Any]:
    """What Google asks of whoever buys a name. It goes to Google alone: not on the screen again, not
    to the server, not into the line for the architect."""
    v.say("ጎግል ስሙን የሚገዛው ማን እንደሆነ ይጠይቃል። የሚጽፉት ወደ ጎግል ብቻ ይሄዳል። በላቲን ፊደላት ይጻፉ።",
          "Google asks who buys the name. What you type goes only to Google. Use Latin letters.")  # fmt: skip
    latin = r"[ -~]{2,60}"
    who = _ask(v, "ሙሉ ስምዎ (ወይም የድርጅቱ ስም)", "Your full name (or the company's)", latin)
    email = v.ask_address("የእርስዎ የኢሜይል አድራሻ። ጎግል በ15 ቀናት ውስጥ እዚያ እንዲያረጋግጡ ይጠይቃል።",
                          "Your email address. Google asks you there to confirm it, within 15 days.")  # fmt: skip
    phone = _ask(v, "ስልክ ቁጥርዎ ከአገር ኮዱ ጋር፣ ለምሳሌ +251 911223344", "Your phone number with its country, as in +251 911223344",
                 r"\+251 ?[1-9][0-9 ]{7,11}|\+[1-9][0-9]{0,2} [0-9 ]{5,14}")  # fmt: skip
    code, rest = ("+251", phone[4:]) if phone.startswith("+251") else tuple(phone.split(" ", 1))
    street = _ask(v, "መንገድ፣ ወረዳና የቤት ቁጥር", "Street, woreda and house number", latin)
    city = _ask(v, "ከተማ፣ ለምሳሌ Addis Ababa", "City, as in Addis Ababa", latin)
    region = _ask(v, "ክልል፣ ለምሳሌ Addis Ababa", "Region, as in Addis Ababa", latin)
    postal = _ask(
        v,
        "የፖስታ ኮድ፣ ለምሳሌ 1000። ከሌለዎት Enter ብቻ።",
        "Postal code, as in 1000. None: only Enter.",
        r"[A-Za-z0-9 -]{2,12}",
        empty=True,
    )
    country = _ask(
        v, "የአገር ኮድ በሁለት ፊደላት፣ ለኢትዮጵያ ET", "Country in two letters, ET for Ethiopia", r"[A-Za-z]{2}"
    ).upper()
    v.keep_secret(
        who, email, phone, rest, rest.replace(" ", ""), street, *([postal] if postal else [])
    )
    address = {
        "regionCode": country,
        "administrativeArea": region,
        "locality": city,
        "addressLines": [street],
        "recipients": [who],
    }
    if postal:
        address["postalCode"] = postal
    return {
        "allContacts": {
            "email": email,
            "phoneNumber": f"{code}.{rest.replace(' ', '')}",
            "postalAddress": address,
        }
    }


def _buy(v: Visit, name: str, zone: str) -> str:
    """Asks Google for the name and its price, and buys it only after a yes of its own. "taken": the
    founder wants another one; "bought"."""
    out = v.patient(
        "ask whether the name is free",
        "domains",
        "registrations",
        "get-register-parameters",
        name,
        "--format=json",
    )
    try:
        offer = json.loads(out or "{}")
        free = str(offer.get("availability") or "UNKNOWN")
        price = offer.get("yearlyPrice") or {}
        cost = f"{int(price.get('units') or 0)}.{int(price.get('nanos') or 0) // 10_000_000:02d} {price.get('currencyCode') or ''}".strip()
    except (ValueError, AttributeError, TypeError):
        raise Trouble("google_answer_unreadable") from None
    if free != "AVAILABLE":
        words = {
            "UNAVAILABLE": (
                "ሌላ ሰው አስቀድሞ ይዞታል፤ ወይም የራስዎ ትዕዛዝ ገና እየተፈጸመ ነው",
                "somebody else has it already, or an order of your own is still on its way",
            ),
            "UNSUPPORTED": (
                "ጎግል እንደዚህ የሚያልቁ ስሞችን አይሸጥም፤ ሌላ ቦታ መግዛት ይቻላል",
                "Google sells no names with this ending; it may be sold elsewhere",
            ),
        }.get(free, ("ጎግል ነጻ መሆኑን አሁን መናገር አልቻለም", "Google cannot say now whether it is free"))
        v.say(f"{name}፦ {words[0]}።", f"{name}: {words[1]}.")
        return "taken"
    if not price.get("currencyCode") or cost.startswith("0.00"):
        raise Trouble("google_named_no_price", name)
    v.say(f"{name} ነጻ ነው። ዋጋው በየዓመቱ {cost} ነው። በየዓመቱ በራሱ ይታደሳል፤ እስኪያቆሙት ድረስ ይከፈላል። የመጀመሪያው ዓመት ወዲያውኑ ይከፈላል።",
          f"{name} is free. It costs {cost} each year. It is renewed by itself each year, and paid for until you "
          "stop it. The first year is paid now.")  # fmt: skip
    if not v.yes("በዚህ ዋጋ መግዛት ይፈልጋሉ? (ከመግዛቴ በፊት አንድ ጊዜ እንደገና እጠይቃለሁ)",
                 "Do you want to buy it at this price? (I ask once more before I buy)"):  # fmt: skip
        return "taken"
    given = _the_owner(v)
    notices = []
    if "HSTS_PRELOADED" in (offer.get("domainNotices") or []):
        notices.append("hsts-preloaded")  # it always opens encrypted; so does the site
    ways = [str(x) for x in offer.get("supportedPrivacy") or []]
    if "REDACTED_CONTACT_DATA" in ways:
        privacy = "redacted-contact-data"
    else:
        if not v.yes("ለዚህ ስም ጎግል አድራሻዎን መደበቅ አይችልም፦ ስምዎን፣ ስልክዎንና አድራሻዎን ማንም ማየት ይችላል። ይቀጥል?",
                     "For this name Google cannot hide who you are: everybody can read your name, phone and "
                     "address. Go on?"):  # fmt: skip
            return "taken"
        privacy = "public-contact-data"
        notices.append("public-contact-data-acknowledgement")
    path = v.work / "owner.json"  # JSON is YAML too, which gcloud asks for
    path.write_text(json.dumps(given), encoding="utf-8")
    path.chmod(0o600)
    words_ = ["domains", "registrations", "register", name, f"--contact-data-from-file={path}",
              f"--contact-privacy={privacy}", f"--yearly-price={cost}", f"--cloud-dns-zone={zone}"]  # fmt: skip
    if notices:
        words_.append(f"--notices={','.join(notices)}")
    try:
        # Everything is looked at by Google first, and nothing is bought by that.
        v.must(
            "let Google look at the order, without buying", *words_, "--validate-only", "--quiet"
        )
        if not v.yes(f"አሁን {name} ልግዛ? {cost}፣ በየዓመቱ። ከዚህ በኋላ ገንዘቡ አይመለስም።",
                     f"Shall I buy {name} now? {cost}, each year. After this the money does not come back."):  # fmt: skip
            return "taken"
        v.at = "buy the name"
        # From here on it may be paid for, whatever is heard of it: when the phone is gone, or the answer.
        # The place for its lines was named in the order, so it is never taken away again.
        v.undo.clear()
        v.stays = _MAY_BE_BOUGHT
        # Asked for once and never by itself a second time.
        done = v.gcloud(*words_, "--quiet", timeout=900)
    finally:
        path.unlink(missing_ok=True)
    if not done.ok:
        # The answer may have been lost behind the purchase: only Google's own list says it.
        for _ in range(4):
            try:
                if _bought_or_on_its_way(_registered(v, name)):
                    break
            except Trouble:
                pass
            v.wait(15)
        else:
            v.at = "buy the name"
            v.say(f"ስሙ መገዛቱን ማረጋገጥ አልቻልኩም። እንደገና ከመግዛትዎ በፊት እዚህ ይመልከቱ፦ {DOMAINS_PAGE}\n"
                  "ገጹ ስምምነቶችን እንዲቀበሉ ከጠየቀ እዚያው ይቀበሉና ይህን እርምጃ እንደገና ያድርጉ።",
                  f"I could not see that the name was bought. Look here before you buy it again: {DOMAINS_PAGE}\n"
                  "Should that page ask you to accept terms, accept them there and do this step again.")  # fmt: skip
            raise Trouble("not_known_to_be_bought", done.why())
    v.say(f"{name} ተገዝቷል። ጎግል ለእርስዎ ኢሜይል ይልካል፦ በ15 ቀናት ውስጥ በውስጡ ያለውን ሊንክ ይጫኑ፤ አለበለዚያ ስሙ ይቆማል።",
          f"{name} is bought. Google sends you an email: press the link in it within 15 days, or the name is "
          "switched off.")  # fmt: skip
    return "bought"


def _zone_of(v: Visit, name: str) -> str:
    """The place at Google where the lines of the name stand; "" when there is none."""
    out = v.patient(
        "look for the lines of the name", "dns", "managed-zones", "list", "--format=json"
    )
    try:
        there = json.loads(out or "[]")
    except ValueError:
        raise Trouble("google_answer_unreadable") from None
    return next((str(z["name"]) for z in there
                 if z.get("dnsName") == f"{name}." and z.get("visibility", "public") == "public"), "")  # fmt: skip


def _line_there(v: Visit, zone: str, name: str, kind: str) -> dict[str, Any] | None:
    there = v.must_json(f"look at {kind} of {name}", "dns", "record-sets", "list", f"--zone={zone}",
                        f"--name={name}.", f"--type={kind}")  # fmt: skip
    return next((x for x in there or [] if x.get("type") == kind), None)


def _gone(v: Visit, *words: str) -> None:
    v.must("take back what was made", *words)


def _place_away(v: Visit, zone: str) -> Callable[[], None]:
    return lambda: _gone(v, "dns", "managed-zones", "delete", zone)


def _write_line(v: Visit, zone: str, name: str, kind: str, values: list[str]) -> bool:
    """One line of the name, as it must be; what stood there before comes back when the step fails."""
    before = _line_there(v, zone, name, kind)
    if before is not None and sorted(before.get("rrdatas") or []) == sorted(values):
        return False
    where = [f"--zone={zone}", f"--type={kind}"]

    def put(what: str, data: list[str], ttl: int) -> None:
        # Another sign than the comma between them: a line may hold one (gcloud topic escaping).
        text = data[0] if len(data) == 1 and "," not in data[0] else "^|^" + "|".join(data)
        v.must(
            f"write {kind} of {name}",
            "dns",
            "record-sets",
            what,
            f"{name}.",
            *where,
            f"--ttl={ttl}",
            f"--rrdatas={text}",
        )

    if before is None:
        v.remember(
            f"the line {kind} of {name}",
            lambda: _gone(v, "dns", "record-sets", "delete", f"{name}.", *where),
        )
        put("create", values, 300)
    else:
        old = [str(x) for x in before["rrdatas"]]
        v.remember(
            f"the line {kind} of {name}", lambda: put("update", old, int(before.get("ttl") or 300))
        )
        put("update", values, 300)
    after = _line_there(v, zone, name, kind)
    if after is None or sorted(after.get("rrdatas") or []) != sorted(values):
        raise Trouble("google_keeps_something_else", f"{kind} of {name}")
    return True


def _not_in_use(v: Visit, name: str, state: str) -> None:
    """Google has an entry for the name, and the name is not the founder's to use. An order that failed was
    not paid for, and its entry has to go before the name can be ordered again."""
    if state != "REGISTRATION_FAILED":
        v.say(f"{name} በጎግል መለያዎ ውስጥ አለ፤ አሁን ግን አይሠራም ({state})። ጎግል የላከልዎትን ኢሜይልና ይህን ገጽ ይመልከቱ፦ {DOMAINS_PAGE}",
              f"{name} stands in your Google account and does not work now ({state}). Look at the email that Google "
              f"sent you, and at this page: {DOMAINS_PAGE}")  # fmt: skip
        raise Trouble("the_name_does_not_work", state)
    v.say(f"{name}ን ለመግዛት የተደረገው ያለፈው ሙከራ አልተሳካም፤ አልተከፈለበትም። መዝገቡን አንስቼ እንደገና እጠይቃለሁ።",
          f"An earlier order of {name} failed, and was not paid for. I take its entry away and ask anew.")  # fmt: skip
    v.must("take the failed order away", "domains", "registrations", "delete", name, "--quiet")


def _name_servers(of: Any) -> list[str]:
    return sorted(str(x).lower().rstrip(".") for x in of or [])


def _it_asks_here(v: Visit, name: str, zone: str) -> None:
    """The lines of a name count only at the name servers that its registration names. A zone that was made
    anew, or a name that was led from somewhere else, may have others: then nobody reads what is written.
    Asked last, when the lines stand: a name that is led to an empty place leads nowhere."""
    entry = v.must_json("look at your name", "domains", "registrations", "describe", name)
    asks = _name_servers(
        ((entry.get("dnsSettings") or {}).get("customDns") or {}).get("nameServers")
    )
    place = v.must_json("look at the place for its lines", "dns", "managed-zones", "describe", zone)
    here = _name_servers(place.get("nameServers"))
    if not here:
        raise Trouble("google_answer_unreadable", "nameServers")
    if asks == here:
        return
    if not v.yes(
        f"የ{name} መስመሮች አሁን የሚነበቡት ሌላ ቦታ ነው ({', '.join(asks) or '?'})። እዚህ እንዲነበቡ ላድርግ? በዚያ ያሉ ሌሎች መስመሮች፣ ለምሳሌ ለኢሜይል፣ ከዚያ በኋላ አይሠሩም። ነጻ ነው።",
        f"The lines of {name} are read at another place now ({', '.join(asks) or '?'}). Shall I lead it here? "
        "Other lines that stand there, for email perhaps, count no more afterwards. It costs nothing.",
    ):  # fmt: skip
        raise Trouble("the_name_is_led_from_elsewhere", ", ".join(asks))
    v.undo.clear()
    v.stays = _NAME_STAYS
    v.must("lead the name here", "domains", "registrations", "configure", "dns", name,
           f"--cloud-dns-zone={zone}", "--disable-dnssec", "--quiet", timeout=900)  # fmt: skip


def step_domain(v: Visit) -> None:
    found = v.facts(again=True)
    if not found.get("can_move"):
        raise Trouble("the_server_has_an_older_version")
    dashed = re.fullmatch(
        r"(\d{1,3}-\d{1,3}-\d{1,3}-\d{1,3})\.sslip\.io", str(found.get("base") or "")
    )
    if not dashed:
        raise Trouble("no_address_of_the_site")
    number = dashed.group(1).replace("-", ".")
    v.switch_on("compute.googleapis.com")
    _the_number_stays(v, number)
    while True:
        name = _which_name(v, str(found.get("domain") or ""))
        at_google = v.yes(
            "ስሙ በዚህ የጎግል መለያ ውስጥ ይሁን? y፦ እዚህ እገዛዋለሁ ወይም እዚህ አስቀድሞ አለ። n፦ ሌላ ቦታ ገዝቼዋለሁ ወይም እገዛዋለሁ።",
            "Shall the name be in this Google account? y: I buy it here, or it is here already. "
            "n: I bought it, or shall buy it, somewhere else.",
        )
        if not at_google:
            break
        v.switch_on("domains.googleapis.com")
        v.switch_on("dns.googleapis.com")
        there = _registered(v, name)
        if there is not None and not _bought_or_on_its_way(there):
            _not_in_use(v, name, str(there.get("state")))
            there = None
        zone = _zone_of(v, name)
        if not zone:
            zone = "markx-" + name.replace(".", "-")[:56].strip("-")
            v.remember("the place for the lines of the name", _place_away(v, zone))
            v.must("make the place for its lines", "dns", "managed-zones", "create", zone,
                   f"--dns-name={name}.", f"--description={BRAND}")  # fmt: skip
        if there is None:
            if _buy(v, name, zone) == "taken":
                left = v.put_back()
                if left:
                    raise Trouble("google_refused", ", ".join(left))
                if not v.yes("ሌላ ስም ልሞክር?", "Shall I try another name?"):
                    v.say(
                        "ምንም አልተገዛም፤ ድረ-ገጹ በነበረበት አድራሻ አለ።",
                        "Nothing was bought; the site stays where it is.",
                    )
                    return
                continue
            # It is paid for: the place for its lines stays, whatever comes next.
            v.undo.clear()
            v.stays = _NAME_STAYS
        else:
            v.say(f"{name} አስቀድሞ የእርስዎ ነው።", f"{name} is yours already.")
        for one in (name, f"www.{name}"):
            _write_line(v, zone, one, "A", [number])
            if _line_there(v, zone, one, "AAAA") is not None:
                raise Trouble("another_line_leads_elsewhere", f"AAAA of {one}")
        if there is not None:
            _it_asks_here(v, name, zone)
        v.undo.clear()
        v.say(
            f"{name} እና www.{name} ወደ ሰርቨሩ {number} ይመራሉ።",
            f"{name} and www.{name} lead to the server, {number}.",
        )
        break
    if not at_google:
        v.say("ስሙን በገዙበት ድረ-ገጽ ላይ «DNS» የሚለውን ይክፈቱና እነዚህን ሁለት መስመሮች ይጻፉ። ሌሎች A ወይም AAAA መስመሮች ለእነዚሁ ስሞች ካሉ ይሰርዟቸው።",
              "Open \"DNS\" on the page of whoever sold you the name, and write these two lines. Remove any other "
              "line of kind A or AAAA for the same two names.")  # fmt: skip
        v.line(f"   {name}        A    {number}      (Name / Host: @)")
        v.line(f"   www.{name}    A    {number}      (Name / Host: www)\n")
        v.say("ከጻፉ በኋላ Enter ይጫኑ።", "When they are written, press Enter.")
        if v.read().lower() == "x":
            raise Leave
    v.stays = _NAME_STAYS
    _move(v, name, found)


def _move(v: Visit, name: str, found: dict[str, Any]) -> None:
    v.say(f"አሁን ሰርቨሩ ድረ-ገጹን ወደ {name} ያዛውራል፦ ሰርተፊኬት ይጠይቃል፣ ሁሉንም ሊንኮች ይቀይራል፣ ከዚያ ራሱን ይፈትሻል። እስከ 10 ደቂቃ ሊወስድ ይችላል። "
          "እስኪረጋገጥ ድረስ ድረ-ገጹ በነበረበት ይቆያል።",
          f"Now the server moves the site to {name}: it asks for the certificate, changes every link, and looks at "
          "itself. It may take up to 10 minutes. The site stays where it is until that is proven.")  # fmt: skip
    # A new name may need some minutes until everybody knows it.
    said: dict[str, Any] = {}
    for attempt in range(6):
        said = v.server("move", {"domain": name}, timeout=1800)
        if said.get("moved") or "leads nowhere yet" not in str(said.get("why")) or attempt == 5:
            break
        v.say(
            "ስሙ ገና አይታወቅም፤ ከአንድ ደቂቃ በኋላ እንደገና እሞክራለሁ።",
            "The name is not known yet; I try again in a minute.",
        )
        v.wait(60)
    v.at = "server move"
    if not said.get("moved"):
        v.say("ድረ-ገጹ ገና አልተዛወረም፤ በነበረበት አድራሻ እንዳለ ይሠራል። ምክንያቱ ከታች ነው። ከአንድ ሰዓት በኋላ ይህን እርምጃ እንደገና ያድርጉ፤ እንደገና ምንም አይገዛም።",
              "The site has not moved yet; it works where it was. The reason stands below. Do this step again in "
              "an hour; nothing is bought again.")  # fmt: skip
        v.line(f"   {said.get('why')}\n")
        raise Trouble("the_site_has_not_moved_yet", str(said.get("why")))
    v.stays = _SITE_HAS_MOVED
    v.say(f"ድረ-ገጹ አሁን https://{name} ላይ ነው። የቀድሞው አድራሻ ወደዚያ ይመራል።",
          f"The site is at https://{name} now. The address before leads there.")  # fmt: skip
    v.say("ጠባቂው አሁንም የድሮውን አድራሻ ያያል፦ በመጨረሻ ላይ 2 ይጻፉና ያንን እርምጃ እንደገና ያድርጉ።",
          "The monitor still looks at the address before: at the end type 2 and do that step once more.")  # fmt: skip
    opened = found.get("search_engines") == "allow"
    if opened or not v.yes(
        "ድረ-ገጹን እንደ Google ላሉ የፍለጋ ድረ-ገጾች አሁን ልክፈተው? እውነተኛ ሱቆችና ምርቶች ሲኖሩ y ይበሉ። በኋላም ይቻላል።",
        "Shall I open the site for search engines such as Google now? Say y once there are real shops and "
        "products. It can be done later too.",
    ):
        return
    v.server("search-engines", {"open": True}, timeout=900)
    v.say("ክፍት ነው፤ የፍለጋ ድረ-ገጾች በጥቂት ቀናት ወይም ሳምንታት ውስጥ ያሳዩታል።",
          "It is open; search engines show it within some days or weeks.")  # fmt: skip


# -- 7. the site's own email (D-197) ----------------------------------------------------------

SERVICES = {
    "1": (
        "Amazon SES",
        "email-smtp.eu-central-1.amazonaws.com",
        "v=spf1 include:amazonses.com ~all",
    ),
    "2": ("Resend", "smtp.resend.com", ""),
    "3": ("SMTP2GO", "mail.smtp2go.com", ""),
    "4": ("", "", ""),
}
SERVER_NAME = r"(?=.{4,190}$)([a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,24}"
# NAME KIND VALUE, as every mail service shows its lines.
_A_LINE = re.compile(r"(\S{1,190})\s+(TXT|CNAME|MX)\s+(\S.{0,1500})", re.IGNORECASE)


def _as_google_keeps_it(kind: str, value: str) -> str:
    value = value.strip()
    if kind == "TXT":
        text = value.strip('"').replace('" "', "")
        # Pieces of 255 letters at most, each in quotes (RFC 1035).
        return " ".join(
            '"' + text[i : i + 255].replace('"', '\\"') + '"' for i in range(0, len(text), 255)
        )
    if kind == "MX":
        number, _, host = value.partition(" ")
        if not number.isdigit() or not host.strip():
            raise ValueError(value)
        return f"{number} {host.strip().rstrip('.')}."
    return value.rstrip(".") + "."


def _lines_for_email(v: Visit, name: str, spf: str) -> list[str]:
    """The lines that show an email to be genuine: at Google they are written here; elsewhere the
    founder writes them. Gives the names of the DKIM lines that were pasted."""
    v.switch_on("dns.googleapis.com")
    zone = _zone_of(v, name)
    policy = "v=DMARC1; p=none"
    if not zone:
        v.say("የስሙ መስመሮች በጎግል አይደሉም። ስሙን በገዙበት ድረ-ገጽ «DNS» ላይ የኢሜይል አገልግሎትዎ የሚያሳይዎትን መስመሮች ሁሉ፣ እነዚህንም ይጻፉ፦",
              "The lines of the name do not stand at Google. On the page of whoever sold you the name, under "
              '"DNS", write every line that your mail service shows you, and these:')  # fmt: skip
        if spf:
            v.line(f"   {name}           TXT    {spf}")
        v.line(f"   _dmarc.{name}    TXT    {policy}\n")
        v.say("በv=spf1 የሚጀምር መስመር አስቀድሞ ካለ ሁለተኛ አይጨምሩ፦ በዚያው መስመር ውስጥ ከመጨረሻው ቃል በፊት አዲሱን include:… ያስገቡ። ሁለት መስመሮች እንደሌሉ ይቆጠራሉ።",
              "Does a line that begins with v=spf1 stand there already? Then add no second one: put the new "
              "include:… into that line, before its last word. Two such lines count as none.")  # fmt: skip
        return []
    v.say("የኢሜይል አገልግሎትዎ የሚያሳያቸውን መስመሮች አንድ በአንድ ይለጥፉ፦ ስም፣ ዓይነት፣ ይዘት። ለምሳሌ፦\n"
          f"   abc._domainkey.{name} CNAME abc.dkim.amazonses.com\nሁሉንም ሲጨርሱ Enter ብቻ ይጫኑ።",
          "Paste the lines that your mail service shows you, one after the other: name, kind, value. As in the "
          "line above. When all are there, press only Enter.")  # fmt: skip
    dkim, written = [], 0
    while True:
        typed = v.read()
        if typed.lower() == "x":
            raise Leave
        if not typed:
            break
        found = _A_LINE.fullmatch(typed.replace("\t", " ").strip())
        try:
            if found is None:
                raise ValueError(typed)
            at, kind = found.group(1).strip(".").lower(), found.group(2).upper()
            value = _as_google_keeps_it(kind, found.group(3))
        except ValueError:
            v.say("ይህን መስመር አልገባኝም፦ ስም፣ ከዚያ TXT፣ CNAME ወይም MX፣ ከዚያ ይዘት።",
                  "I do not understand this line: a name, then TXT, CNAME or MX, then the value.")  # fmt: skip
            continue
        # A service shows a name with the domain or without it.
        at = name if at == "@" else at if at == name or at.endswith(f".{name}") else f"{at}.{name}"
        values = [value]
        if kind == "TXT":
            values = _beside(v, zone, at, value)
        _write_line(v, zone, at, kind, values)
        written += 1
        if "._domainkey" in at:
            dkim.append(at.partition("._domainkey")[0])
        v.say(f"ተጽፏል፦ {at} {kind}", f"Written: {at} {kind}. The next one, or only Enter.")
    there = " ".join((_line_there(v, zone, name, "TXT") or {}).get("rrdatas") or []).lower()
    if spf and not all(w in there for w in spf.lower().split() if w.startswith("include:")):
        _write_line(v, zone, name, "TXT", _beside(v, zone, name, _as_google_keeps_it("TXT", spf)))
    if _line_there(v, zone, f"_dmarc.{name}", "TXT") is None:
        _write_line(v, zone, f"_dmarc.{name}", "TXT", [_as_google_keeps_it("TXT", policy)])
    v.undo.clear()  # they are right, whatever the mail server says
    v.stays = _WHAT_STAYED["the_mail_service_refused"]
    v.say(
        f"የኢሜይል መስመሮቹ ተጽፈዋል ({written} እና DMARC)።",
        f"The lines for email are written ({written}, and DMARC).",
    )
    return list(dict.fromkeys(dkim))


def _joined_spf(lines: list[str]) -> str:
    """One line of several: whoever may send by one of them, each once and in its order. What stands last
    ("all": what becomes of everybody else) is that of the first line that has one. A line may also lead to
    somebody else's rule ("redirect"), which counts only where it has no "all": it joins the others as they do
    ("include"), for a redirect beside an "all" is read by nobody (RFC 7208, 6.1)."""
    senders: list[str] = []
    ends: list[str] = []
    for line in lines:
        words = line.replace('" "', "").strip('"').split()[1:]
        everybody = [word for word in words if re.fullmatch(r"[+~?-]?all", word.lower())]
        ends += everybody
        for word in words:
            if word in everybody:
                continue
            if word.lower().startswith("redirect="):
                if everybody:
                    continue
                word = "include:" + word.partition("=")[2]
            if word.lower() not in [one.lower() for one in senders]:
                senders.append(word)
    return _as_google_keeps_it("TXT", " ".join(["v=spf1", *senders, ends[0] if ends else "~all"]))


def _beside(v: Visit, zone: str, at: str, value: str) -> list[str]:
    """The other TXT lines of the name stay. A name may have one SPF line alone, for two count as none:
    who is named in the new one joins those who are there, and nobody is taken off (D-206)."""
    there = [str(x) for x in (_line_there(v, zone, at, "TXT") or {}).get("rrdatas") or []]
    if value.lower().startswith('"v=spf1'):
        before = [x for x in there if x.lower().startswith('"v=spf1')]
        there = [x for x in there if x not in before]
        value = _joined_spf([*before, value])
    if value.lower().startswith('"v=dmarc1'):
        there = []
    return [*(x for x in there if x != value), value]


def _try_the_mail(v: Visit, mail: dict[str, str], title: str) -> None:
    """All of a mail service's settings at once, tried with one email; the ones before come back when it
    does not go out."""
    if not v.address:
        v.address = v.ask_address(
            "የሙከራ ኢሜይል ወደ የትኛው አድራሻ ልላክ?", "To which address shall I send a test email?"
        )
    v.say(
        "ሰርቨሩ ላይ እየሞከርኩ ነው። እስከ 10 ደቂቃ ሊወስድ ይችላል።",
        "I am trying it on the server. It may take up to 10 minutes.",
    )
    answer = v.server("new-email", {**mail, "send_to": v.address}, timeout=2400)  # fmt: skip
    v.at = "server new-email"
    if answer.get("email") != "new":
        if mail["server"] == "smtp.gmail.com":
            v.say("ጂሜይል አልተቀበለውም፤ የድሮው ተመልሷል። App password የዚሁ ሳጥን መሆኑን ያረጋግጡ።",
                  "Gmail did not take it; the old one is back. See that the app password is one of this very mailbox.")  # fmt: skip
        else:
            v.say("የመልዕክት ሰርቨሩ አልተቀበለውም፤ የድሮው ተመልሷል። ብዙ አገልግሎቶች መጀመሪያ መለያዎን ያጸድቃሉ።",
                  "The mail server did not take it; the old one is back. Many services first have to approve your account.")  # fmt: skip
        raise Trouble("the_mail_service_refused", str(answer.get("why")))
    v.proven = True
    v.say(f"ኢሜይሎቹ አሁን ከ{mail['address']} ይላካሉ{f' ({title})' if title else ''}። የሙከራ ኢሜይል ወደ {v.address} ተልኳል፤ ሳጥንዎን ይመልከቱ።",
          f"Emails come from {mail['address']} now{f' ({title})' if title else ''}. A test email is on its way to {v.address}; look in "
          "that mailbox.")  # fmt: skip
    if answer.get("genuine"):
        v.line(f"   {answer['genuine']}\n")
    if answer.get("secrets_copy") == "failed":
        raise Trouble(
            "new_secrets_not_all_taken",
            "the new secrets work; deploy.sh escrow-secrets failed: run it again",
        )


def _back_to_gmail(v: Visit) -> None:
    """From a mail service to a mailbox of Gmail again (D-206), without the domain's own sender. The lines
    at the name stay: they harm nothing, and another day they are needed again."""
    mailbox = v.ask_address(
        "ኢሜይሎቹ ከየትኛው የጂሜይል አድራሻ ይላኩ?", "From which Gmail address shall the emails come?"
    )
    password = _hidden(
        v, GOOGLE_PASSWORD,
        "የጂሜይሉን App password ይለጥፉ (16 ፊደላት፣ https://myaccount.google.com/apppasswords)። አይታይም። ለመተው Enter ብቻ ይጫኑ።",
        "Paste an app password of that mailbox (16 letters, https://myaccount.google.com/apppasswords). It is not "
        "shown. Press only Enter to leave it.",
        "App password 16 ፊደላት ብቻ ነው። የጂሜይሉን የራሱን የይለፍ ቃል አያስገቡ።",
        "An app password is 16 letters. Never type the mailbox's own password.",
    )  # fmt: skip
    if not password:
        v.say("ምንም አልተቀየረም።", "Nothing was changed.")
        return
    _try_the_mail(v, {
        "address": mailbox, "server": "smtp.gmail.com", "user": "", "password": password, "dkim": "",
    }, "Gmail")  # fmt: skip
    v.say("ጂሜይል በቀን ወደ 400 ኢሜይሎች ብቻ ይልካል፦ በ«ቅንብሮች» ውስጥ email.daily_totalን ወደ 399 ይመልሱ፤ email.reply_toን ባዶ ያድርጉት።",
          "Gmail sends only about 400 emails a day: in the staff area under \"Settings\" put email.daily_total back "
          "to 399, and empty email.reply_to.")  # fmt: skip


def step_email(v: Visit) -> None:
    found = v.facts(again=True)
    name = str(found.get("domain") or "")
    if not name or found.get("host") != name:
        raise Trouble("the_site_has_no_domain_yet")
    which = _ask(v, "የትኛው የኢሜይል አገልግሎት ነው?\n1. Amazon SES\n2. Resend\n3. SMTP2GO\n4. ሌላ\n5. ወደ ጂሜይል መመለስ",
                 "Which mail service is it? (4: another one; 5: back to Gmail)", r"[1-5]")  # fmt: skip
    if which == "5":
        _back_to_gmail(v)
        return
    title, server, spf = SERVICES[which]
    shown = _ask(
        v,
        "የመልዕክት ሰርቨሩ ስም (SMTP server / endpoint)" + (f"። {server} ከሆነ Enter ብቻ።" if server else ""),
        "The name of its mail server (SMTP server / endpoint)" + (f". If it is {server}: only Enter." if server else ""),
        SERVER_NAME, empty=bool(server),
    )  # fmt: skip
    server = (shown or server).lower()
    dkim = _lines_for_email(v, name, spf)
    if not dkim and which != "2":
        typed = _ask(
            v, "የDKIM መስመሮቹ ስሞች፣ ከ._domainkey በፊት ያለው፣ በነጠላ ሰረዝ ተለያይተው። ካላወቁ Enter ብቻ።",
            "The names of the DKIM lines, what stands before ._domainkey, with commas between. Not known: only Enter.",
            r"[A-Za-z0-9_., -]{1,300}", empty=True,
        )  # fmt: skip
        dkim = [
            x.partition("._domainkey")[0].strip(".")
            for x in re.split(r"[\s,]+", typed)
            if x.strip(".")
        ]
    while True:
        sender = v.ask_address(f"ኢሜይሎቹ ከየትኛው አድራሻ ይላኩ? ለምሳሌ፦ hello@{name}",
                               f"From which address shall the emails come? As in: hello@{name}")  # fmt: skip
        if sender.lower().endswith(f"@{name}"):
            break
        v.say(f"አድራሻው በ@{name} ማለቅ አለበት።", f"The address must end with @{name}.")
    user = re.sub(
        r"\s",
        "",
        _ask(v, "የመግቢያ ስሙ (SMTP user name)", "Its sign-in name (SMTP user name)", r"[!-~]{2,254}"),
    )
    v.keep_secret(user)
    password = ""
    while not password:
        v.say(
            "የይለፍ ቃሉን (SMTP password / API key) ይለጥፉ። አይታይም።",
            "Paste its password (SMTP password / API key). It is not shown.",
        )
        password = v.read(hidden=True).strip()
        if password.lower() == "x":
            raise Leave
        v.keep_secret(password)
        if not re.fullmatch(r"[!-&(-\[\]-~]{8,250}", password):
            v.say("ይህ እንዲህ ሊሆን አይችልም፤ እንደገና ይለጥፉ።", "It cannot be like that; paste it once more.")
            password = ""
    _try_the_mail(v, {
        "address": sender, "server": server, "user": user, "password": password, "dkim": ",".join(dkim),
    }, title)  # fmt: skip
    v.say("በድረ-ገጹ ላይ፣ በሰራተኞች ክፍል «ቅንብሮች» ውስጥ ሁለት ነገሮች ያስገቡ፦ ሰዎች ሲመልሱ የሚደርስበትን አድራሻ (email.reply_to) እና አገልግሎቱ "
          "በቀን የሚፈቅድልዎን ብዛት (email.daily_total)።",
          'On the site, in the staff area under "Settings", enter two things: the address where people\'s answers go '
          "(email.reply_to), and how many emails a day your service allows you (email.daily_total).")  # fmt: skip


# -- 8. signing in with Google (D-205) --------------------------------------------------------

CLIENTS_PAGE = f"https://console.cloud.google.com/auth/clients?project={PROJECT}"
GOOGLE_CLIENT = re.compile(r"[A-Za-z0-9_-]{1,200}\.apps\.googleusercontent\.com")
GOOGLE_SECRET = re.compile(r"[A-Za-z0-9_-]{10,200}")


def step_google(v: Visit) -> None:
    found = v.facts(again=True)
    name = str(found.get("domain") or "")
    if not name or found.get("host") != name:
        raise Trouble("the_site_has_no_domain_yet")
    v.say(f"በመመሪያው («በGoogle መግባት») ያሉትን እርምጃዎች በዚህ ገጽ ላይ ይሥሩ፦\n   {CLIENTS_PAGE}\n"
          "በ«Authorized redirect URIs» ውስጥ በትክክል ይህን ይጻፉ፦",
          'Do the taps of the runbook ("Signing in with Google") on that page. Under "Authorized redirect '
          'URIs" write exactly this:')  # fmt: skip
    v.line(f"   https://{name}/google\n")
    client = _ask(v, "Google የሰጠዎትን «Client ID» ይለጥፉ። በ.apps.googleusercontent.com ያበቃል።",
                  'Paste the "Client ID" that Google shows. It ends in .apps.googleusercontent.com.',
                  GOOGLE_CLIENT.pattern)  # fmt: skip
    secret = _hidden(
        v, GOOGLE_SECRET, "አሁን «Client secret»ን ይለጥፉ። አይታይም። ለመተው Enter ብቻ ይጫኑ።",
        'Now paste the "Client secret". It is not shown. Press only Enter to leave it.',
        "ይህ እንዲህ ሊሆን አይችልም፤ እንደገና ይለጥፉ።", "It cannot be like that; paste it once more.",
    )  # fmt: skip
    if not secret:
        v.say("ምንም አልተቀየረም።", "Nothing was changed.")
        return
    v.say("Googleን እየጠየቅሁ፣ ከዚያ በሰርቨሩ ላይ እያስገባሁ ነው። እስከ 5 ደቂቃ ሊወስድ ይችላል።",
          "I ask Google, and then put them on the server. It may take up to 5 minutes.")  # fmt: skip
    answer = v.server("google-words", {"client": client, "secret": secret}, timeout=1800)
    v.at = "server google-words"
    v.proven = True
    if answer.get("known") == "yes":
        v.say("Google ሁለቱን ቃላት ያውቃቸዋል። ሰዎች አሁን በGoogle መግባት ይችላሉ።",
              "Google knows the two words. People can sign in with Google now.")  # fmt: skip
    else:
        v.say("ሁለቱ ቃላት በሰርቨሩ ላይ ናቸው፤ ግን Google ለጥያቄዬ አልመለሰም። ራስዎ ይሞክሩት፦",
              "The two words are on the server, but Google did not answer my question. Try it yourself:")  # fmt: skip
    v.line(f"   https://{name}/am/sign-in\n")
    if answer.get("secrets_copy") == "failed":
        raise Trouble(
            "new_secrets_not_all_taken",
            "the new secrets work; deploy.sh escrow-secrets failed: run it again",
        )


# -- the whole visit --------------------------------------------------------------------------

STEPS = [
    Step("pictures",
         "The pictures store: everybody may open a picture, nobody may list them.\n"
         "Price: nothing by the month; today less than one US cent, for the requests.\n"
         f"({STORAGE_PRICES}, read on {PRICES_READ})",
         "የሥዕሎቹ ማከማቻ፦ ማንም ሰው ሥዕልን ይከፍታል፤ ዝርዝሩን ግን ማንም አያይም።\n"
         "ዋጋ፦ ወርኃዊ ክፍያ የለም፤ ዛሬ ለጥያቄዎቹ ከአንድ የአሜሪካ ሳንቲም ያነሰ።", step_pictures),
    Step("monitor",
         "A monitor: Google opens your site every 5 minutes, and sends you an email when it "
         "fails twice.\n"
         "Price: free. It makes about 52,600 looks a month; Google gives 1,000,000 a month free, "
         "then 0.30 US dollars for 1,000.\n"
         f"({MONITORING_PRICES}, read on {PRICES_READ})",
         "ጠባቂ፦ ጎግል ጣቢያዎን በየ5 ደቂቃው ይከፍታል፤ ሁለት ጊዜ ካልተሳካ ኢሜይል ይልክልዎታል።\n"
         "ዋጋ፦ ነጻ። በወር ወደ 52,600 ጊዜ ያያል፤ ጎግል በወር 1,000,000 በነጻ ይሰጣል፤ ከዚያ በላይ ለ1,000 0.30 ዶላር።",
         step_monitor),
    Step("key",
         "The key that opens the backups: into Google's Secret Manager, on paper, and then off "
         "the server.\n"
         "Price: free up to 6 secrets in your Google account; above that 0.06 US dollars a month "
         f"for each.\n({SECRETS_PRICES}, read on {PRICES_READ})",
         "የምትኬዎቹ መክፈቻ ቁልፍ፦ ወደ ጎግል Secret Manager፣ በወረቀት፣ ከዚያ ከሰርቨሩ ላይ ይነሳል።\n"
         "ዋጋ፦ በጎግል መለያዎ እስከ 6 ሚስጥሮች ነጻ፤ ከዚያ በላይ ለእያንዳንዱ በወር 0.06 ዶላር።", step_key),
    Step("drill",
         "A test: the newest backup is opened and restored here, in Cloud Shell, and then "
         "removed.\n"
         f"Price: Cloud Shell is free ({SHELL_PRICES}, read on {PRICES_READ}). Reading the backup out of "
         "its store may cost up to 0.12 US dollars for each GB: Google does not say how it counts "
         f"Cloud Shell.\n({STORAGE_PRICES})",
         "ሙከራ፦ የቅርቡ ምትኬ እዚህ በCloud Shell ይከፈታል፣ ይመለሳል፣ ከዚያ ይጠፋል።\n"
         "ዋጋ፦ Cloud Shell ነጻ ነው። ምትኬውን ከማከማቻው ማንበብ ለእያንዳንዱ GB እስከ 0.12 ዶላር "
         "ሊያስከፍል ይችላል፤ ጎግል Cloud Shellን እንዴት እንደሚቆጥር አይናገርም።", step_drill),
    Step("secrets",
         "New secrets: a new Telegram bot token and a new Gmail app password.\n"
         "Price: nothing.",
         "አዲስ ሚስጥሮች፦ የቴሌግራም ቦቱ አዲስ ቶከን እና የጂሜይሉ አዲስ App password።\n"
         "ዋጋ፦ ምንም።", step_secrets),
    Step("domain",
         "The domain: a name of its own for the site, instead of the server's number.\n"
         "Price: the name costs once a year what Google shows before you say yes (.com, .net and .org: 12 US "
         "dollars). Its lines at Google: 0.20 US dollars a month, and 0.40 for each million questions. The "
         "server's number: as much as today, about 3.65 a month.\n"
         f"({DOMAIN_PRICES}, {DNS_PRICES}, {IP_PRICES}, read on {DOMAIN_PRICES_READ})",
         "አድራሻው፦ በሰርቨሩ ቁጥር ፈንታ ለድረ-ገጹ የራሱ ስም።\n"
         "ዋጋ፦ ስሙ በዓመት አንድ ጊዜ፣ እሺ ከማለትዎ በፊት ጎግል የሚያሳየውን ያህል (.com፣ .net እና .org፦ 12 ዶላር)። መስመሮቹ በጎግል፦ በወር 0.20 "
         "ዶላር፣ ለእያንዳንዱ ሚሊዮን ጥያቄም 0.40። የሰርቨሩ ቁጥር፦ እንደ ዛሬው፣ በወር ወደ 3.65 ዶላር።", step_domain),
    Step("email",
         "Email from the site's own domain, with any mail service. First do the step before this one, and open an "
         "account at the mail service.\n"
         "Price: nothing at Google; the mail service has its own.",
         "ኢሜይል ከድረ-ገጹ ከራሱ አድራሻ፣ በማንኛውም የኢሜይል አገልግሎት። መጀመሪያ ከዚህ በፊት ያለውን እርምጃ ያድርጉ፣ በኢሜይል አገልግሎቱም መለያ ይክፈቱ።\n"
         "ዋጋ፦ በጎግል ምንም፤ የኢሜይል አገልግሎቱ የራሱ ዋጋ አለው።", step_email),
    Step("google",
         "People sign in with Google. First do step 6, the domain.\n"
         "Price: nothing.",
         "ሰዎች በGoogle እንዲገቡ። መጀመሪያ እርምጃ 6ን፣ አድራሻውን፣ ይጨርሱ።\n"
         "ዋጋ፦ ምንም።", step_google),
]  # fmt: skip


def do_step(v: Visit, number: int) -> None:
    step = STEPS[number - 1]
    v.step, v.at, v.proven, v.stays = step.key, "begin", False, None
    v.undo.clear()
    v.line(f"\n========== {number} / {len(STEPS)} ==========")
    v.say(step.am, step.en)
    if not v.yes("ይህን አሁን ላድርገው?", "Shall I do this now?"):
        v.results.setdefault(step.key, "left out")
        return
    try:
        step.run(v)
        v.results[step.key] = "done"
    except Trouble as trouble:
        _failed(v, trouble, number)
    except (Leave, KeyboardInterrupt):
        _failed(v, Trouble(_CLOSED), number)
        raise Leave from None
    except Exception as exc:
        _failed(v, Trouble("unexpected", f"{type(exc).__name__} line {_where(exc)}"), number)


def _where(exc: BaseException) -> int:
    trace, line = exc.__traceback__, 0
    while trace is not None:
        if trace.tb_frame.f_code.co_filename == __file__:
            line = trace.tb_lineno
        trace = trace.tb_next
    return line


def _failed(v: Visit, trouble: Trouble, number: int) -> None:
    at = v.at
    # Nothing stops what is put back now: neither a phone that is gone nor a second Ctrl-C.
    names = (signal.SIGHUP, signal.SIGTERM, signal.SIGINT)
    before = [signal.signal(name, signal.SIG_IGN) for name in names]
    v.results[v.step] = "failed"
    left = v.put_back()
    detail = EMAIL.sub("<email>", BOT_TOKEN.sub("***", v.clean(trouble.detail)))
    detail = " ".join("".join(c if c.isprintable() else " " for c in detail).split())[:300]
    parts = [
        f"MARKX-VISIT step {number} {v.step}", f"at: {at}", trouble.code, detail,
        f"NOT PUT BACK: {', '.join(left)}" if left else "",
        "the step itself was proven before" if v.proven else "",
        f"{datetime.now(UTC):%Y-%m-%dT%H:%MZ}",
    ]  # fmt: skip
    line = " | ".join(p for p in parts if p)
    v.for_the_architect.append(line)
    # What was begun on the server ends there, whatever became of the phone.
    code = "server_not_reached" if at in _GOES_ON and trouble.code == _CLOSED else trouble.code
    if left and not v.proven:
        v.say("ይህ እርምጃ አልተሳካም፤ ሁሉንም መመለስም አልተቻለም። አሁኑኑ ለአርክቴክትዎ ይደውሉ።",
              "This step did not succeed, and not everything could be put back. Call your "
              "architect now.")  # fmt: skip
    else:
        am, en = _TIDYING if v.proven else _WHAT_STAYED.get(code, v.stays or _PUT_BACK)
        v.say(f"ይህ እርምጃ አልተሳካም። {am}", f"This step did not succeed. {en}")
    v.say("ይህን አንድ መስመር ቀድተው ለአርክቴክትዎ ይላኩ፦", "Copy this one line to your architect:")
    v.line(line)
    v.line()
    if trouble.code != _CLOSED:
        for name, handler in zip(names, before, strict=True):
            signal.signal(name, handler)


_CLOSED = "closed_by_the_founder"
_GOES_ON = (
    "server new-secrets", "server take-key-away", "server record-drill", "server move",
    "server search-engines", "server new-email", "server google-words",
)  # fmt: skip
_PUT_BACK = ("የቀየርኩት ሁሉ ወደነበረበት ተመልሷል።", "Whatever I had changed is put back.")
_NAME_STAYS = (
    "ስሙና መስመሮቹ እንዳሉ ናቸው፤ ሁለተኛ ጊዜ አይከፈልም። ድረ-ገጹ በነበረበት አድራሻ ይሠራል። ይህን እርምጃ እንደገና ያድርጉ።",
    "The name and its lines stay, and nothing is paid twice. The site works at the address where it was. "
    "Do this step again.",
)
_MAY_BE_BOUGHT = (
    "ጎግል ስሙን እየገዛ ሊሆን ይችላል። ከጥቂት ደቂቃዎች በኋላ ይህን እርምጃ እንደገና ያድርጉ፦ ስሙ ተገዝቶ ከሆነ ያየዋል፤ ሁለተኛ ጊዜ አይገዛውም። ድረ-ገጹ በነበረበት አድራሻ ይሠራል።",
    "Google may be buying the name at this moment. Do this step again in some minutes: if it is bought it sees "
    "that, and never buys it twice. The site works at the address where it was.",
)
_SITE_HAS_MOVED = (
    "ድረ-ገጹ ግን በአዲሱ አድራሻ ነው፤ ስሙም እንዳለ ይቆያል።",
    "But the site is at its new address, and the name stays.",
)
_TIDYING = (
    "ዋናው ሥራ ግን ተረጋግጧል፤ ያልተሳካው የመጨረሻው ማጽዳት ብቻ ነው። እርምጃውን እንደገና ማድረግ ይችላሉ።",
    "Its main work is done and proven; only the tidying at the end failed. You can do it again.",
)
_NOT_RUNNING = (
    "ጣቢያው አሁን አይሠራም! የድሮዎቹ ሚስጥሮች ተመልሰዋል፤ ጣቢያው ግን አልተነሳም። አሁኑኑ ለአርክቴክትዎ ይደውሉ።",
    "THE SITE IS NOT RUNNING. The old secrets are back, but the site did not start. Call your "
    "architect now.",
)
_WHAT_STAYED = {
    "the_two_files_do_not_fit": (
        "ምንም አልተቀየረም። አዲስ ስሪት በመምጣት ላይ ነው፣ ወይም ኔትወርኩ ተቋርጦ ነበር፦ ከ5 ደቂቃ በኋላ ያንኑ መስመር እንደገና ይለጥፉ።",
        "Nothing was changed. A new version is just arriving, or the network broke: paste the same "
        "line again in 5 minutes.",
    ),
    "nobody_is_signed_in": (
        "ምንም አልተቀየረም። እዚህ የተከፈተ የጎግል መለያ የለም፦ ያንኑ መስመር እንደገና ይለጥፉ፣ ጎግል ሲጠይቅ «Authorize» ይጫኑ።",
        "Nothing was changed. No Google account is open here: paste the same line again, and press "
        '"Authorize" when Google asks.',
    ),
    "the_project_is_not_shown": (
        "ምንም አልተቀየረም። ምን ማድረግ እንዳለብዎ ከላይ ተጽፏል።",
        "Nothing was changed. What to do stands above.",
    ),
    "code_not_fetched": (
        f"የ{BRAND_AM}ን ኮድ ከGitHub ማምጣት አልተቻለም። በምትኬውና በሰርቨሩ ላይ ምንም አልተቀየረም።",
        f"{BRAND}'s code could not be fetched from GitHub. Nothing was changed in the backups or on "
        "the server.",
    ),
    "server_the_site_is_not_running": _NOT_RUNNING,
    "server_the_files_are_not_put_back": (
        "የድሮዎቹን ሚስጥሮች ወደ ሰርቨሩ መመለስ አልተቻለም። አሁኑኑ ለአርክቴክትዎ ይደውሉ።",
        "The old secrets could NOT be put back on the server. Call your architect now.",
    ),
    "server_the_old_bot_token_does_not_answer": (
        "የድሮዎቹ ሚስጥሮች ተመልሰዋል፤ ጣቢያውም ይሠራል። ነገር ግን ቴሌግራም የድሮውን የቦት ቶከን አይቀበልም ወይም "
        "አይመልስም፦ በቴሌግራም መግባት ላይሠራ ይችላል። ይህን እርምጃ አሁኑኑ እንደገና ያድርጉ።",
        "The old secrets are back and the site runs. But Telegram does not take the old bot token, "
        "or does not answer: signing in with Telegram may not work. Do this step again now.",
    ),
    "server_still_busy": (
        "ሰርቨሩ የቀደመውን ለውጥ ገና እየጨረሰ ነው። ከ10 ደቂቃ በኋላ እንደገና ይሞክሩ።",
        "The server is still finishing the change before this one. Try again in 10 minutes.",
    ),
    "picture_does_not_open": (
        "የድሮው ፈቃድ ተመልሷል፤ ሥዕሎቹ በጥቂት ደቂቃዎች ውስጥ ይከፈታሉ።",
        "The old role is back; the pictures open again within some minutes.",
    ),
    "list_is_still_open": (
        "ሥዕሎቹ ይከፈታሉ፤ ዝርዝሩ ግን አሁንም ክፍት ነው።",
        "The pictures open, but the list is still open too.",
    ),
    "the_paper_is_wrong_and_no_key_is_on_the_server": (
        "ቁልፉ አሁን ያለው በSecret Manager ውስጥ ብቻ ነው። አዲስ ወረቀት ይውሰዱና አሁኑኑ እንደገና ይጻፉት።",
        "The only good copy of the key is in Secret Manager now. Take a new sheet and write it "
        "again at once.",
    ),
    "new_secrets_not_all_taken": (
        "የትኛው እንደሠራና የትኛው እንዳልሠራ ከላይ ተጽፏል።",
        "Above stands which one works and which one does not.",
    ),
    "server_not_reached": (
        "ከሰርቨሩ ምንም መልስ አልመጣም፤ እንዴት እንደቆመ ለማየት ይህን እርምጃ እንደገና ያድርጉ።",
        "No answer came from the server; do this step again to see how it stands.",
    ),
    "the_server_has_an_older_version": (
        "ምንም አልተቀየረም። ሰርቨሩ ገና የቆየ ስሪት አለው፦ መጀመሪያ አዲሱን ስሪት ያስነሱ (መመሪያው «የአድራሻው ቀን»፣ ደረጃ 1)።",
        "Nothing was changed. The server still has an older version: start the newest one first (the runbook "
        '"The day of the domain", step 1).',
    ),
    "the_number_is_not_ours": (
        "ምንም አልተቀየረም። ቁጥሩ ለዘለቄታው የእርስዎ ካልሆነ ስም ወደ እሱ መምራት አይበጅም።",
        "Nothing was changed. As long as the number is only lent, no name should lead to it.",
    ),
    "the_site_has_not_moved_yet": _NAME_STAYS,
    "the_name_does_not_work": _NAME_STAYS,
    "the_name_is_led_from_elsewhere": (
        "ምንም አልተቀየረም። ስሙ አሁን በሚነበብበት ቦታ ሊተውት ከፈለጉ ይህን እርምጃ እንደገና ያድርጉና «በዚህ የጎግል መለያ ውስጥ ይሁን?» ሲባሉ n ይበሉ፦ እዚያ የሚጻፉትን ሁለት መስመሮች ያሳይዎታል።",
        'Nothing was changed. To leave the name where it is read now, do this step again and say n at "in this '
        'Google account": it shows you the two lines to write there.',
    ),
    "not_known_to_be_bought": (
        "ከመቀጠልዎ በፊት ከላይ ያለውን ገጽ ይመልከቱ። ስሙ እዚያ ካለ ይህን እርምጃ እንደገና ያድርጉ፤ ሁለተኛ ጊዜ አይገዛም።",
        "Look at the page above before you go on. If the name stands there, do this step again; it is not bought twice.",
    ),
    "the_site_has_no_domain_yet": (
        "ምንም አልተቀየረም። መጀመሪያ እርምጃ 6ን ይጨርሱ።",
        "Nothing was changed. Finish step 6 first.",
    ),
    "the_mail_service_refused": (
        "ኢሜይል እንደበፊቱ ይላካል። የተጻፉት መስመሮች እንዳሉ ይቆያሉ።",
        "Emails go out as before. The lines that were written stay.",
    ),
    "server_google_does_not_know_the_client": (
        "ምንም አልተቀየረም። Google እነዚህን ሁለት ቃላት አያውቃቸውም፦ ሁለቱንም ከዚያው ከአንድ ገጽ እንደገና ይቅዱ።",
        "Nothing was changed. Google does not know these two words: copy both once more, from the same page.",
    ),
    "server_google_does_not_know_the_address": (
        "ምንም አልተቀየረም። በGoogle ገጽ ላይ በ«Authorized redirect URIs» ውስጥ ያለው አድራሻ ከላይ እንደሚታየው በትክክል አልተጻፈም። ያስተካክሉት፣ ጥቂት ደቂቃዎች ይጠብቁ፣ ይህን እርምጃ እንደገና ያድርጉ።",
        'Nothing was changed. The address under "Authorized redirect URIs" on Google\'s page is not exactly the one '
        "shown above. Correct it, wait some minutes, and do this step again.",
    ),
    "the_drill_failed": (
        "ውጤቱ በሰርቨሩ ተመዝግቧል። በምትኬው ላይ ምንም አልተቀየረም።",
        "The result is entered on the server. Nothing was changed in the backups.",
    ),
}


def _the_two_files_fit() -> bool:
    try:
        other = (Path(__file__).resolve().parent / "google_visit_server.py").read_bytes()
    except OSError:
        return False
    return hashlib.sha256(other).hexdigest() == SERVER_FILE


def begin(v: Visit) -> None:
    v.say(f"ሰላም! ይህ የ{BRAND_AM} የጎግል ክላውድ ጉብኝት ነው። ስምንት እርምጃዎች አሉ፤ ከእያንዳንዱ በፊት እጠይቅዎታለሁ።",
          f"Hello! This is {BRAND}'s visit to Google Cloud. There are eight steps, and I ask before "
          "each one.")  # fmt: skip
    v.at = "look at the two files"
    if not _the_two_files_fit():
        raise Trouble("the_two_files_do_not_fit")
    look_who_is_here(v)


def look_who_is_here(v: Visit) -> None:
    """The Google account that is open in Cloud Shell, and that it is the one with the site's project."""
    v.say("አሁን ጎግልን እጠይቃለሁ። ጎግል በራሱ መስኮት ፈቃድ ሊጠይቅዎት ይችላል፦ «Authorize» የሚለውን ይጫኑ። "
          "በኋላም እንደገና ከጠየቀ ያንኑ ይጫኑ።",
          "Now I ask Google. Google may ask for your permission in a window of its own: press "
          '"Authorize". Should it ask again later, press the same.')  # fmt: skip
    v.hint = ("ጎግል ፈቃድ እየጠየቀ ከሆነ «Authorize» ይጫኑ።",
              'If Google is asking for permission, press "Authorize".')  # fmt: skip
    v.at = "who is here"
    account = v.gcloud(
        "auth", "list", "--filter=status:ACTIVE", "--format=value(account)", bare=True
    )
    if not account.ok or not account.out.strip():
        raise Trouble("nobody_is_signed_in", account.why() if not account.ok else "")
    who = account.out.strip().splitlines()[0]
    v.line(f"የተከፈተው የጎግል መለያ / the Google account that is open: {who}")
    v.at = "open the project"
    project = v.gcloud("projects", "describe", PROJECT, "--format=value(projectNumber)")
    if not project.ok:
        v.say(f"አሁን የተከፈተው የጎግል መለያ {who} ነው፤ የ{BRAND_AM}ን ፕሮጀክት አያሳየኝም።\n"
              f"1. {BRAND_AM} ያለበት መለያ ሌላ ነው? ይህን አድራሻ በዚሁ አሳሽ ይክፈቱ፣ ትክክለኛውን መለያ ይምረጡ፣ "
              f"እዚያ በሚከፈተው ጥቁር ሰሌዳ ላይ ያንኑ መስመር እንደገና ይለጥፉ፦\n   {CHOOSE_ACCOUNT}\n"
              "2. መለያው ትክክለኛው ነው? እንግዲያው ጎግል ፈቃድዎን አላገኘ ይሆናል፦ ያንኑ መስመር እንደገና ይለጥፉ፣ "
              "ጎግል ሲጠይቅ «Authorize» ይጫኑ።",
              f"The Google account that is open now is {who}. It does not show me {BRAND}'s "
              "project.\n"
              f"1. Is {BRAND} in another account? Open this address in the same browser, choose the "
              "right account, and paste the same line again on the black board that opens "
              f"there:\n   {CHOOSE_ACCOUNT}\n"
              "2. Is it the right account? Then Google may not have your permission: paste the "
              'same line again, and press "Authorize" when Google asks.')  # fmt: skip
        raise Trouble("the_project_is_not_shown", project.why())
    v.hint = ("", "")
    number = project.out.strip()
    if number != PROJECT_NUMBER:
        raise Trouble("another_project", number[:40])


def visit(v: Visit) -> None:
    begin(v)
    for number in range(1, len(STEPS) + 1):
        do_step(v, number)
    while True:
        v.say("አንድ እርምጃ እንደገና ለማድረግ ቁጥሩን (1-8) ይጻፉ። ለመጨረስ Enter ብቻ ይጫኑ።",
              "To do a step again, type its number (1-8). To finish, press only Enter.")  # fmt: skip
        chosen = v.read()
        if chosen in ("", "x"):
            return
        if chosen in "12345678" and len(chosen) == 1:
            do_step(v, int(chosen))


def finish(v: Visit) -> None:
    words = {
        "done": "ተደርጓል / done",
        "failed": "አልተሳካም / did not succeed",
        "left out": "ተዘሏል / left out",
    }
    v.line("\n==============================")
    for number, step in enumerate(STEPS, 1):
        v.line(f"{number}. {step.key}: {words[v.results.get(step.key, 'left out')]}")
    if v.for_the_architect:
        v.say("\nለአርክቴክትዎ የሚላኩ መስመሮች፦", "Lines to copy to your architect:")
        for line in v.for_the_architect:
            v.line(line)
    v.line()
    v.say("ይህን እርምጃ ሁሉ ሌላ ጊዜ መድገም ይቻላል፤ ያንኑ መስመር እንደገና ይለጥፉ።",
          "Every step can be done again another day: paste the same line again.")  # fmt: skip


def tidy(v: Visit) -> None:
    """Nothing of the visit stays in Cloud Shell: neither the folder it worked in,
    nor what the pasted line fetched: the two files and the name, or the copy of the code as the line
    before D-160 did it."""
    v.close()
    shutil.rmtree(v.work, ignore_errors=True)
    fetched, me = (Path.home() / "markx-visit").resolve(), Path(__file__).resolve()
    ours = {
        "google_visit.py", "google_visit_server.py", "google_rescue.py", "name.json", "__pycache__",
    }  # fmt: skip
    if (me.parent == fetched and {x.name for x in fetched.iterdir()} <= ours) or (
        fetched in me.parents and (fetched / ".git").is_dir()
    ):
        shutil.rmtree(fetched, ignore_errors=True)


def paper_to_key(target: str) -> int:
    """`google_visit.py paper-to-key FILE`: the key file again, from the paper."""
    path = Path(target)
    if path.exists():
        print(f"{path}: አለ / exists already")
        return 1
    groups = []
    for number in range(1, 18):
        while True:
            print(f"ቡድን {number} / group {number}\n> ", end="", flush=True)
            typed = sys.stdin.readline()
            if typed == "":
                return 1
            typed = re.sub(r"\s", "", typed).upper()
            if re.fullmatch(r"[0-9A-F]{4}", typed):
                groups.append(typed)
                break
            print("4 ምልክቶች፦ 0-9 እና A-F / 4 signs: 0-9 and A-F")
    if groups.pop() != check_group(groups):
        print("አንድ ምልክት ተሳስቷል፤ የመጨረሻው ቡድን ከሌሎቹ ጋር አይስማማም።")
        print("One sign is wrong: the last group does not fit the others.")
        return 1
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(handle, "w", encoding="ascii") as out:
        out.write(groups_to_key(groups) + "\n")
    print(f"{path}: ተጽፏል / written")
    return 0


def _the_phone_is_gone(*_: object) -> None:
    for name in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(name, signal.SIG_IGN)  # what is being put back now is put back whole
    raise Leave


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "paper-to-key":
        return paper_to_key(argv[1])
    if argv:
        print("google_visit.py            አንድ ጉብኝት / one visit")
        print("google_visit.py paper-to-key FILE")
        return 2
    os.umask(0o077)
    v = Visit()
    for name in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(name, _the_phone_is_gone)
    try:
        visit(v)
    except (Leave, KeyboardInterrupt):
        v.line()
    except Trouble as trouble:
        v.step = "begin"
        _failed(v, trouble, 0)
    finally:
        with contextlib.suppress(OSError):  # a phone that is gone hears nothing
            finish(v)
        tidy(v)
    return 1 if "failed" in v.results.values() else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
