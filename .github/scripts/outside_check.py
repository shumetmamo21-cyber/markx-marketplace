#!/usr/bin/env python3
"""Somebody looks from outside (D-143; the first half of F-18).

All of MarkX's own alerts run on the server that they watch. When it stops, nobody hears
of it. So GitHub looks every half hour, from its own machines, at what a visitor and the
operators need: the home page, whether the API is ready, whether the worker runs, and how
long the site's certificate lasts. `.github/workflows/outside-check.yml` starts it.

It only reads. When something fails it looks again after five minutes; when it fails
again it opens ONE issue in this repository, in English and Amharic, says there when other
things fail than before, and closes it with a word when all is well. The certificate has
an issue of its own. An issue counts as this script's by a mark in its text, and only when
GitHub's own robot wrote it: in a public repository everybody can write one.

Python's own library only: nothing is installed. Its settings come from the workflow:
  MARKX_SITE            the address of the site, without a slash at the end
  GITHUB_REPOSITORY, GITHUB_TOKEN, GITHUB_API_URL    given by GitHub
  OUTSIDE_CHECK_WAIT    seconds between the two looks (300)
Tests: apps/api/tests/deployment/test_d143_somebody_looks_from_outside.py
"""

from __future__ import annotations

import json
import os
import re
import signal
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

# Seconds for one answer from the network, and for one place as a whole: a site that sends
# a byte now and then has not answered either.
TIMEOUT = 20
PLACE_SECONDS = 40
# A certificate that ends sooner is told.
CERTIFICATE_DAYS = 14
# The name, from its one place (D-196). One of these stands on the home page: its title is in Amharic,
# where it leads first. An earlier name is right too, until the new version is on the server.
_NAME = json.loads(
    (Path(__file__).resolve().parents[2] / "brand" / "name.json").read_text(encoding="utf-8")
)
BRAND, BRAND_AM = str(_NAME["latin"]), str(_NAME["amharic"])
NAMES = tuple(
    str(one[letters]) for one in (_NAME, *_NAME["earlier"]) for letters in ("amharic", "latin")
)
ROBOT = "github-actions[bot]"
# Between two tries of a call to GitHub.
RETRY_SECONDS = 5
ADDIS_ABABA = timezone(timedelta(hours=3))
# What is looked at, and what it is to people.
PLACES = (
    ("/", "the home page", "መነሻ ገጹ"),
    ("/api/v1/healthz/ready", "the API and its database", "ኤፒአዩና የመረጃ ቋቱ"),
    ("/api/v1/healthz/worker", "the worker (messages, deadlines, hiding old prices)",
     "ሠራተኛው ፕሮግራም (መልዕክቶች፣ የጊዜ ገደቦች፣ የቆዩ ዋጋዎችን መደበቅ)"),
)  # fmt: skip
DOWN = f"{BRAND} does not answer / {BRAND_AM} አይመልስም"
CERTIFICATE = f"{BRAND}'s certificate ends soon / የ{BRAND_AM} የምስክር ወረቀት በቅርቡ ያበቃል"


@dataclass(frozen=True)
class Failure:
    address: str
    what_en: str
    what_am: str
    why: str
    certificate: bool = False


def now_text() -> tuple[str, str]:
    """In English and in Amharic, both in Addis Ababa's time."""
    now = f"{datetime.now(ADDIS_ABABA):%Y-%m-%d %H:%M}"
    return f"{now} (Addis Ababa)", f"{now} (የአዲስ አበባ ሰዓት)"


@contextmanager
def _at_most(seconds: float) -> Iterator[None]:
    """Whatever stands in it ends with a `TimeoutError` after so long."""

    def over(*_: object) -> None:
        raise TimeoutError

    before = signal.signal(signal.SIGALRM, over)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


class _SameSite(urllib.request.HTTPRedirectHandler):
    """The home page leads to the visitor's language. Never to another site."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        if urlsplit(newurl).netloc != urlsplit(req.full_url).netloc:
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def look(site: str) -> list[Failure]:
    """Each place once: what does not answer as it should, and how it failed."""
    opener = urllib.request.build_opener(_SameSite)
    failures = []
    for path, what_en, what_am in PLACES:
        address = site + path
        request = urllib.request.Request(address, headers={"User-Agent": "outside-check"})
        why, certificate = "", False
        try:
            with _at_most(PLACE_SECONDS), opener.open(request, timeout=TIMEOUT) as answer:
                body = answer.read(1_000_000)
                if answer.status != 200:
                    why = f"HTTP {answer.status}"
                elif path == "/" and not any(name.encode() in body for name in NAMES):
                    why = f"it answers, but not with {BRAND}'s page"
        except urllib.error.HTTPError as error:
            why = f"HTTP {error.code}"
        except Exception as error:  # a timeout, a refused connection, a bad certificate
            reason = getattr(error, "reason", error)
            why = type(reason).__name__ if isinstance(reason, Exception) else str(reason)[:80]
            if isinstance(reason, ssl.SSLCertVerificationError):
                certificate, why = True, f"the certificate: {reason.verify_message}"
        if why:
            failures.append(Failure(address, what_en, what_am, why, certificate))
    return failures


def certificate_ends(site: str) -> datetime | None:
    """The last day of the site's certificate; None when it cannot be read (the site
    does not answer then, which `look` says)."""
    where = urlsplit(site)
    if where.scheme != "https":
        return None
    context = ssl.create_default_context()
    try:
        with (
            _at_most(PLACE_SECONDS),
            socket.create_connection((where.hostname, where.port or 443), TIMEOUT) as plain,
            context.wrap_socket(plain, server_hostname=where.hostname) as secure,
        ):
            found = secure.getpeercert() or {}
        return datetime.fromtimestamp(ssl.cert_time_to_seconds(str(found["notAfter"])), UTC)
    except (OSError, KeyError, ValueError):
        return None


# -- the one issue ----------------------------------------------------------------------


class GitHub:
    def __init__(self, api: str, repository: str, token: str) -> None:
        self._base = f"{api.rstrip('/')}/repos/{repository}"
        self._token = token

    def _call(self, method: str, path: str, body: dict | None = None):  # type: ignore[no-untyped-def]
        request = urllib.request.Request(
            self._base + path, method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {self._token}", "Accept": "application/vnd.github+json",
                "Content-Type": "application/json", "User-Agent": "outside-check",
            },
        )  # fmt: skip
        # GitHub may fail for a moment. A new issue is not asked for twice: the first may
        # have come through, and the next look sees whether it did.
        tries = 1 if path == "/issues" else 3
        for attempt in range(1, tries + 1):
            try:
                with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:
                    return json.load(answer)
            except urllib.error.HTTPError as error:
                if error.code < 500 or attempt == tries:
                    raise
            except OSError:
                if attempt == tries:
                    raise
            time.sleep(RETRY_SECONDS)

    def open_issue(self, mark: str) -> dict | None:
        """This script's own open issue with that mark: written by GitHub's robot."""
        for page in range(1, 11):
            found = self._call("GET", f"/issues?state=open&per_page=100&page={page}")
            for issue in found:
                mine = (issue.get("user") or {}).get("login") == ROBOT
                if mine and "pull_request" not in issue and mark in (issue.get("body") or ""):
                    return issue
            if len(found) < 100:
                return None
        return None

    def create(self, title: str, body: str) -> None:
        self._call("POST", "/issues", {"title": title, "body": body})

    def update(self, number: int, body: str) -> None:
        """A comment, which sends an email, and then its own text: should GitHub fail
        between the two, the next look says it once more, and never not at all."""
        self._call("POST", f"/issues/{number}/comments", {"body": body})
        self._call("PATCH", f"/issues/{number}", {"body": body})

    def close(self, number: int, words: str) -> None:
        self._call("PATCH", f"/issues/{number}", {"state": "closed", "state_reason": "completed"})
        self._call("POST", f"/issues/{number}/comments", {"body": words})


def mark(what: str) -> str:
    """Stands unseen in the text of an issue: whose it is, whatever its title becomes."""
    return f"<!-- outside-check: {what} -->"


def _failing(body: str) -> str:
    """The unseen list of what fails, in an issue's text."""
    found = re.search(r"<!-- failing: (.*?) -->", body)
    return found[1] if found else ""


def down_text(failures: list[Failure], since: tuple[str, str]) -> str:
    lines = [f"* {f.address} – {f.what_en} / {f.what_am}: `{f.why}`" for f in failures]
    certificate = any(f.certificate for f in failures)
    # A certificate needs other steps than a server, so it counts as another failure.
    failing = " ".join([*(f.address for f in failures), *(["certificate"] if certificate else [])])
    english = [
        "1. **The certificate of the site has ended or is not valid.** The server may run well; "
        "browsers refuse it. Do what `docs/runbooks/tls-certificates.md` says.",
    ] if certificate else [
        "1. Open the site on your own phone, with mobile data. If it opens, wait for the next "
        "look (half an hour).",
        "2. If it does not open: look in the console of the provider whether the server runs. "
        "If it is stopped, start it.",
        "3. If the server runs: sign in to it and follow `docs/runbooks/deploy.md`, "
        "“When the site does not answer”. Only the worker is listed above? Then buyers can "
        "still order; start the worker again.",
    ]  # fmt: skip
    amharic = [
        "1. **የጣቢያው የምስክር ወረቀት አብቅቷል ወይም ትክክል አይደለም።** ሰርቨሩ ደህና ሊሆን ይችላል፤ አሳሾች ግን አይቀበሉትም። "
        "`docs/runbooks/tls-certificates.md` የሚለውን ያድርጉ።",
    ] if certificate else [
        "1. ጣቢያውን በራስዎ ስልክ፣ በሞባይል ዳታ ይክፈቱ። ከተከፈተ ቀጣዩን ምልከታ ይጠብቁ (ግማሽ ሰዓት)።",
        "2. ካልተከፈተ፦ ሰርቨሩ መሥራቱን በአቅራቢው ኮንሶል ይመልከቱ። ከቆመ ያስነሱት።",
        "3. ሰርቨሩ እየሠራ ከሆነ፦ ይግቡና `docs/runbooks/deploy.md` ውስጥ “When the site does not answer” የሚለውን "
        "ይከተሉ። ከላይ የተዘረዘረው ሠራተኛው ፕሮግራም ብቻ ነው? እንግዲያው ገዢዎች አሁንም ማዘዝ ይችላሉ፤ እሱን እንደገና ያስነሱ።",
    ]  # fmt: skip
    return "\n".join(
        [
            f"**Noticed on {since[0]}.** GitHub looked twice, five minutes apart. At the second look "
            "this did not answer as it should:",
            f"**የታወቀው በ{since[1]}።** GitHub በአምስት ደቂቃ ልዩነት ሁለት ጊዜ ተመልክቷል። በሁለተኛው ጊዜ እነዚህ እንደሚገባ አልመለሱም፦",
            "", *lines, "",
            "**What to do first**", "", *english, "",
            "This issue closes by itself when all is well. Closed by hand before that, a new one "
            "opens at the next look.",
            "", "**መጀመሪያ ምን ይደረግ**", "", *amharic, "",
            "ሁሉም ደህና ሲሆን ይህ ጉዳይ በራሱ ይዘጋል። ከዚያ በፊት በእጅ ከተዘጋ በቀጣዩ ምልከታ አዲስ ይከፈታል።",
            "", mark("down"), f"<!-- failing: {failing} -->",
        ]
    )  # fmt: skip


def certificate_text(ends: datetime) -> str:
    day = f"{ends:%Y-%m-%d}"
    return (
        f"The certificate of the site ends on **{day}**. After that day browsers warn every "
        "visitor and nobody can sign in or order. What to do: `docs/runbooks/tls-certificates.md`. "
        "This issue closes by itself once a new one is there.\n\n"
        f"የጣቢያው የምስክር ወረቀት በ**{day}** ያበቃል። ከዚያ ቀን በኋላ አሳሾች እያንዳንዱን ጎብኚ ያስጠነቅቃሉ፤ ማንም መግባትም ማዘዝም "
        "አይችልም። ምን እንደሚደረግ፦ `docs/runbooks/tls-certificates.md`። አዲሱ ሲተካ ይህ ጉዳይ በራሱ ይዘጋል።\n\n"
        f"{mark('certificate')}"
    )


def keep_one(github: GitHub, what: str, title: str, body: str | None, well: str) -> str:
    """Open it when there is something to say and none is open; say it there when other
    things fail than before; close it when there is nothing."""
    issue = github.open_issue(mark(what))
    if body is None:
        if issue is None:
            return "all is well"
        github.close(issue["number"], well)
        return f"closed: #{issue['number']}"
    if issue is None:
        github.create(title, body)
        return "opened"
    if _failing(issue["body"]) != _failing(body):
        github.update(issue["number"], body)
        return f"something else fails now: #{issue['number']}"
    return f"still open: #{issue['number']}"


def main(env: dict[str, str], *, sleep: Callable[[float], None] = time.sleep) -> int:
    site = env["MARKX_SITE"].rstrip("/")
    github = GitHub(
        env.get("GITHUB_API_URL", "https://api.github.com"), env["GITHUB_REPOSITORY"],
        env["GITHUB_TOKEN"],
    )  # fmt: skip
    since = now_text()
    failures = look(site)
    if failures:
        print("first look:", *(f"{f.address}: {f.why}" for f in failures), sep="\n  ")
        sleep(float(env.get("OUTSIDE_CHECK_WAIT", "300")))
        failures = look(site)
    said = keep_one(
        github, "down", DOWN, down_text(failures, since) if failures else None,
        f"All is well again: {now_text()[0]}.\n\nሁሉም እንደገና ደህና ነው፦ {now_text()[1]}።",
    )  # fmt: skip
    print(f"{site}: {said}", *(f"{f.address}: {f.why}" for f in failures), sep="\n  ")
    ends = certificate_ends(site)
    if ends is not None:
        soon = ends - datetime.now(UTC) < timedelta(days=CERTIFICATE_DAYS)
        said = keep_one(
            github, "certificate", CERTIFICATE, certificate_text(ends) if soon else None,
            f"A new certificate is there. It ends on {ends:%Y-%m-%d}.\n\n"
            f"አዲስ የምስክር ወረቀት አለ። በ{ends:%Y-%m-%d} ያበቃል።",
        )  # fmt: skip
        print(f"the certificate ends on {ends:%Y-%m-%d}: {said}")
    # A site that does not answer is told by the issue, not by a red run as well: a red
    # run means that this check itself is broken.
    return 0


if __name__ == "__main__":
    sys.exit(main(dict(os.environ)))
