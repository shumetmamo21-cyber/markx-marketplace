"""Somebody looks from outside (D-143): `.github/scripts/outside_check.py` against a
small site of its own that answers, fails and comes back, and a stand-in for GitHub's
issues. Never the live site, never GitHub.
"""

from __future__ import annotations

import importlib.util
import json
import re
import ssl
import sys
import threading
import time
import urllib.error
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
import yaml

from markx.core.brand import BRAND, named
from tests.standins.smtp import make_certificate

REPO = Path(__file__).resolve().parents[4]
SCRIPT = REPO / ".github" / "scripts" / "outside_check.py"
WORKFLOW = (REPO / ".github" / "workflows" / "outside-check.yml").read_text()
ROBOT = "github-actions[bot]"
# The home page as people get it: its title, in Amharic, from the site's own words.
TITLE = named(
    json.loads((REPO / "apps" / "web" / "messages" / "am.json").read_text())["meta"]["title"]
)
HOME = f"<title>{TITLE}</title>"

spec = importlib.util.spec_from_file_location("outside_check", SCRIPT)
assert spec is not None
assert spec.loader is not None
outside = importlib.util.module_from_spec(spec)
sys.modules["outside_check"] = outside
spec.loader.exec_module(outside)


class Site:
    """Answers with what the test says for each path."""

    def __init__(self) -> None:
        self.says: dict[str, tuple[int, str]] = {
            "/am": (200, HOME),
            "/api/v1/healthz/ready": (200, "{}"),
            "/api/v1/healthz/worker": (200, "{}"),
        }
        self.asked: list[str] = []
        self.drips: set[str] = set()


class GitHubStandIn:
    def __init__(self) -> None:
        self.issues: list[dict[str, Any]] = []
        self.comments: list[tuple[int, str]] = []
        self.tokens: set[str] = set()
        self.fails = 0  # so many calls from now on
        self.refuses_comments = False
        self.creates_and_fails = False

    def add(self, title: str, login: str, **more: Any) -> dict[str, Any]:
        issue = {"number": len(self.issues) + 1, "title": title, "state": "open", "body": "",
                 "user": {"login": login}, **more}  # fmt: skip
        self.issues.append(issue)
        return issue

    @property
    def open(self) -> list[dict[str, Any]]:
        return [issue for issue in self.issues if issue["state"] == "open"]


def _serve(handler: type[BaseHTTPRequestHandler], tls: ssl.SSLContext | None = None) -> Any:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    if tls is not None:
        server.socket = tls.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _site_handler(site: Site) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            site.asked.append(self.path)
            status, body = (307, "") if self.path == "/" else site.says[self.path]
            if status == 0:  # hangs up without a word
                self.connection.close()
                return
            self.send_response(status)
            if status == 307:
                self.send_header("Location", site.says.get("to", (0, "/am"))[1])
            self.end_headers()
            for _ in range(100 if self.path in site.drips else 0):
                try:
                    self.wfile.write(b" ")
                    self.wfile.flush()
                except OSError:
                    return
                time.sleep(0.1)
            self.wfile.write(body.encode())

        def log_message(self, *_: Any) -> None: ...

    return Handler


@pytest.fixture
def site() -> Iterator[tuple[Site, str]]:
    state = Site()
    server = _serve(_site_handler(state))
    yield state, f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def github() -> Iterator[tuple[GitHubStandIn, str]]:
    state = GitHubStandIn()

    class Handler(BaseHTTPRequestHandler):
        def _answer(self, body: Any, status: int = 200) -> None:
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def _body(self) -> Any:
            return json.loads(self.rfile.read(int(self.headers["Content-Length"])))

        def _down(self) -> bool:
            state.fails -= 1
            if state.fails >= 0:
                self._answer({}, 502)
            return state.fails >= 0

        def do_GET(self) -> None:
            if self._down():
                return
            state.tokens.add(self.headers["Authorization"])
            page = int(re.search(r"[?&]page=(\d+)", self.path)[1])  # type: ignore[index]
            assert "state=open" in self.path
            self._answer(state.open[(page - 1) * 100 : page * 100])

        def do_POST(self) -> None:
            body = self._body()
            if self._down():
                return None
            if self.path.endswith("/comments"):
                if state.refuses_comments:
                    return self._answer({}, 502)
                state.comments.append((int(self.path.split("/")[-2]), body["body"]))
                return self._answer({}, 201)
            assert self.path == "/repos/me/markx/issues"
            state.add(body["title"], ROBOT, body=body["body"])
            return self._answer({}, 502 if state.creates_and_fails else 201)

        def do_PATCH(self) -> None:
            issue = state.issues[int(self.path.rsplit("/", 1)[1]) - 1]
            issue.update(self._body())
            self._answer({})

        def log_message(self, *_: Any) -> None: ...

    server = _serve(Handler)
    yield state, f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(outside, "RETRY_SECONDS", 0)


def _run(site: str, api: str, between: Any = None) -> list[float]:
    waited: list[float] = []

    def sleep(seconds: float) -> None:
        waited.append(seconds)
        if between is not None:
            between()

    env = {"MARKX_SITE": site, "GITHUB_API_URL": api, "GITHUB_REPOSITORY": "me/markx",
           "GITHUB_TOKEN": "a-token-of-the-test"}  # fmt: skip
    assert outside.main(env, sleep=sleep) == 0
    return waited


def test_a_site_that_answers_is_looked_at_once_and_nothing_is_written(
    site: tuple[Site, str], github: tuple[GitHubStandIn, str]
) -> None:
    assert _run(site[1], github[1]) == []
    assert site[0].asked == ["/", "/am", "/api/v1/healthz/ready", "/api/v1/healthz/worker"]
    assert github[0].issues == []
    assert github[0].tokens == {"Bearer a-token-of-the-test"}


@pytest.mark.parametrize(
    ("path", "answer", "why"),
    [
        ("/am", (502, ""), "HTTP 502"),
        ("/am", (200, "Welcome to nginx!"), f"not with {BRAND}'s page"),
        ("/api/v1/healthz/ready", (503, "{}"), "HTTP 503"),
        ("/api/v1/healthz/worker", (503, "{}"), "HTTP 503"),
        ("/api/v1/healthz/ready", (0, ""), "RemoteDisconnected"),
    ],
)
def test_it_fails_it_opens_one_issue_and_closes_it_when_it_comes_back(
    site: tuple[Site, str], github: tuple[GitHubStandIn, str], path: str, answer: tuple[int, str],
    why: str,
) -> None:  # fmt: skip
    good = site[0].says[path]
    site[0].says[path] = answer
    assert _run(site[1], github[1]) == [300.0]  # it looks again after five minutes
    (issue,) = github[0].open
    assert issue["title"] == outside.DOWN
    assert why in issue["body"]
    seen = issue["body"].split("<!--")[0]
    assert seen.count(site[1]) == 1  # only what failed
    assert "Noticed on 20" in seen
    for words in ("What to do first", "መጀመሪያ ምን ይደረግ"):
        assert words in issue["body"]
    # Still down half an hour later, and the same: no second one, and no new word.
    _run(site[1], github[1])
    assert (len(github[0].issues), github[0].comments) == (1, [])
    site[0].says[path] = good
    _run(site[1], github[1])
    assert github[0].open == []
    ((number, said),) = github[0].comments
    assert number == issue["number"]
    assert "All is well again" in said
    assert "ደህና" in said
    # Down again: a new one.
    site[0].says[path] = answer
    _run(site[1], github[1])
    assert len(github[0].open) == 1


def test_what_passes_at_the_second_look_was_nothing(
    site: tuple[Site, str], github: tuple[GitHubStandIn, str]
) -> None:
    good = site[0].says["/am"]
    site[0].says["/am"] = (503, "")
    assert _run(site[1], github[1], lambda: site[0].says.update({"/am": good})) == [300.0]
    assert github[0].issues == []


def test_a_server_that_is_gone_and_a_page_that_leads_elsewhere(
    site: tuple[Site, str], github: tuple[GitHubStandIn, str]
) -> None:
    elsewhere = Site()
    other = _serve(_site_handler(elsewhere))
    site[0].says["to"] = (0, f"http://127.0.0.1:{other.server_port}/am")
    _run(site[1], github[1])
    assert "HTTP 307" in github[0].open[0]["body"]
    assert elsewhere.asked == []
    other.shutdown()
    other.server_close()
    github[0].issues.clear()
    _run("http://127.0.0.1:9", github[1])
    body = github[0].open[0]["body"]
    assert body.count("ConnectionRefusedError") == 3


def test_when_more_fails_than_before_the_issue_says_so(
    site: tuple[Site, str], github: tuple[GitHubStandIn, str]
) -> None:
    """First the worker alone, and buyers can order; then the whole site."""
    site[0].says["/api/v1/healthz/worker"] = (503, "{}")
    _run(site[1], github[1])
    site[0].says["/am"] = (502, "")
    _run(site[1], github[1])
    (issue,) = github[0].issues
    ((number, said),) = github[0].comments  # a comment sends an email
    assert (number, said) == (issue["number"], issue["body"])
    assert "HTTP 502" in issue["body"].split("<!--")[0]
    _run(site[1], github[1])
    assert len(github[0].comments) == 1


def test_a_worse_outage_is_said_at_the_next_look_when_github_fails_now(
    site: tuple[Site, str], github: tuple[GitHubStandIn, str]
) -> None:
    site[0].says["/api/v1/healthz/worker"] = (503, "{}")
    _run(site[1], github[1])
    site[0].says["/am"] = (502, "")
    github[0].refuses_comments = True
    with pytest.raises(urllib.error.HTTPError):  # a red run: the check itself could not work
        _run(site[1], github[1])
    github[0].refuses_comments = False
    _run(site[1], github[1])
    assert len(github[0].comments) == 1
    assert "HTTP 502" in github[0].comments[0][1]


def test_a_certificate_that_has_ended_is_another_failure_than_a_server_that_is_off() -> None:
    places = [f"https://x{path}" for path, *_ in outside.PLACES]
    off = [outside.Failure(one, "", "", "ConnectionRefusedError") for one in places]
    old = [outside.Failure(one, "", "", "the certificate: ...", True) for one in places]
    said: list[str] = []

    class Hub:
        body = outside.down_text(off, ("", ""))

        def open_issue(self, _: str) -> dict[str, Any]:
            return {"number": 1, "body": self.body}

        def update(self, _: int, body: str) -> None:
            said.append(body)
            self.body = body

    hub = Hub()
    for failures in (off, old, old, off):
        outside.keep_one(hub, "down", "", outside.down_text(failures, ("", "")), "")
    assert ["tls-certificates.md" in body for body in said] == [True, False]


def test_a_new_issue_is_asked_for_once_only(
    site: tuple[Site, str], github: tuple[GitHubStandIn, str]
) -> None:
    """The first call may have come through although GitHub said that it failed."""
    site[0].says["/am"] = (502, "")
    github[0].creates_and_fails = True
    with pytest.raises(urllib.error.HTTPError):
        _run(site[1], github[1])
    assert len(github[0].issues) == 1
    _run(site[1], github[1])
    assert len(github[0].issues) == 1


def test_a_site_that_sends_a_byte_now_and_then_has_not_answered(
    site: tuple[Site, str], github: tuple[GitHubStandIn, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Two looks at three places, the wait and a slow certificate fit in the run's minutes.
    longest = 2 * len(outside.PLACES) * outside.PLACE_SECONDS + 300 + outside.PLACE_SECONDS
    assert longest < 60 * int(re.search(r"timeout-minutes: (\d+)", WORKFLOW)[1])  # type: ignore[index]
    assert outside.TIMEOUT < outside.PLACE_SECONDS
    monkeypatch.setattr(outside, "PLACE_SECONDS", 0.5)
    site[0].drips.add("/am")
    began = time.monotonic()
    _run(site[1], github[1])
    assert time.monotonic() - began < 5
    assert "TimeoutError" in github[0].open[0]["body"]


def test_github_may_fail_for_a_moment(
    site: tuple[Site, str], github: tuple[GitHubStandIn, str]
) -> None:
    site[0].says["/am"] = (500, "")
    github[0].fails = 2
    _run(site[1], github[1])
    assert len(github[0].open) == 1
    # Its title is changed by hand: it is still the one, and is closed.
    github[0].issues[0]["title"] = "I am looking at it"
    _run(site[1], github[1])
    assert len(github[0].issues) == 1
    site[0].says["/am"] = (200, HOME)
    github[0].fails = 1
    _run(site[1], github[1])
    assert (github[0].open, len(github[0].comments)) == ([], 1)


def test_an_issue_of_somebody_else_with_the_same_title_is_left_alone(
    site: tuple[Site, str], github: tuple[GitHubStandIn, str]
) -> None:
    for n in range(150):
        github[0].add(f"another {n}", "somebody")
    whole = outside.mark("down")
    theirs = github[0].add(outside.DOWN, "somebody", body=whole)
    github[0].add("of nobody", "x", user=None, body=whole)
    request = github[0].add(outside.DOWN, ROBOT, pull_request={}, body=whole)
    _run(site[1], github[1])
    assert (theirs["state"], request["state"], github[0].comments) == ("open", "open", [])
    site[0].says["/am"] = (500, "")
    _run(site[1], github[1])
    assert len(github[0].issues) == 154  # the one it made
    _run(site[1], github[1])
    assert len(github[0].issues) == 154


@pytest.mark.parametrize(("days", "told"), [(13, True), (15, False), (-1, None)])
def test_a_certificate_that_ends_soon_is_told_and_a_new_one_closes_it(
    github: tuple[GitHubStandIn, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    days: int, told: bool | None,
) -> None:  # fmt: skip
    certificate, key = make_certificate(tmp_path, days=days)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate, key)
    server = _serve(_site_handler(Site()), context)
    monkeypatch.setenv("SSL_CERT_FILE", str(certificate))
    monkeypatch.setenv("no_proxy", "localhost,127.0.0.1")
    try:
        _run(f"https://localhost:{server.server_port}", github[1])
        titles = [issue["title"] for issue in github[0].open]
        if told is None:  # it has ended: nobody can open the site
            assert titles == [outside.DOWN]
            body = github[0].open[0]["body"]
            assert "the certificate: certificate has expired" in body
            assert "docs/runbooks/tls-certificates.md" in body
            assert "የምስክር ወረቀት አብቅቷል" in body
            assert "whether the server runs" not in body
            return
        assert titles == ([outside.CERTIFICATE] if told else [])
        if told:
            ends = outside.certificate_ends(f"https://localhost:{server.server_port}")
            assert timedelta(days=12) < ends - datetime.now(UTC) <= timedelta(days=13)
            assert f"{ends:%Y-%m-%d}" in github[0].open[0]["body"]
            _run(f"https://localhost:{server.server_port}", github[1])
            assert len(github[0].issues) == 1
            monkeypatch.setattr(outside, "CERTIFICATE_DAYS", 5)  # as if a new one were there
            _run(f"https://localhost:{server.server_port}", github[1])
            assert github[0].open == []
    finally:
        server.shutdown()
        server.server_close()


def test_both_languages_name_the_same_places_and_the_time_is_addis_ababas() -> None:
    english, amharic = outside.now_text()
    told = datetime.strptime(english[:16], "%Y-%m-%d %H:%M").replace(tzinfo=UTC)
    assert abs(told - datetime.now(UTC) - timedelta(hours=3)) < timedelta(minutes=2)
    assert english[:16] == amharic[:16]
    failures = [outside.Failure("https://x/a", "one", "አንድ", "HTTP 503")]
    text = outside.down_text(failures, ("NOW", "XYZ"))
    assert text.count("NOW") == text.count("XYZ") == 1
    # As many steps in one as in the other.
    assert len(re.findall(r"^\d\. ", text, re.M)) == 6
    assert outside.CERTIFICATE_DAYS == 14


def test_the_workflow_may_only_read_the_code_and_write_issues_and_only_on_main() -> None:
    workflow = yaml.safe_load(WORKFLOW)
    assert workflow["permissions"] == {"contents": "read", "issues": "write"}
    assert set(workflow[True]) == {"schedule", "workflow_dispatch"}  # "on" is a yes in YAML
    ((minutes, *rest),) = [one["cron"].split() for one in workflow[True]["schedule"]]
    first, second = map(int, minutes.split(","))
    assert (second - first, rest) == (30, ["*"] * 4)
    # Never two at once, and none is cut off by the next.
    assert workflow["concurrency"] == {"group": "outside-check", "cancel-in-progress": False}
    (job,) = workflow["jobs"].values()
    assert job["if"] == (
        "github.repository == 'shumetmamo21-cyber/markx-marketplace'"
        " && github.ref == 'refs/heads/main'"
    )
    assert "permissions" not in job
    checkout, look = job["steps"]
    assert checkout["with"] == {
        "persist-credentials": False,
        "sparse-checkout": ".github/scripts\nbrand\n",
    }
    assert look["run"] == "python3 .github/scripts/outside_check.py"
    # GitHub's own token, given for each run; nothing written down.
    assert look["env"] == {"GITHUB_TOKEN": "${{ github.token }}"}
    assert re.findall(r"\$\{\{(.*?)\}\}", WORKFLOW) == [" github.token "]
    # The address stands in one place, and the script has none of its own.
    assert workflow["env"] == {"MARKX_SITE": "https://35-234-81-91.sslip.io"}
    assert (WORKFLOW + SCRIPT.read_text()).count("sslip.io") == 1


def test_every_ready_made_action_is_pinned_to_an_exact_commit() -> None:
    """A tag can be moved to other code by whoever owns the action; a commit cannot."""
    used = [
        (file.name, line.strip())
        for file in sorted((REPO / ".github" / "workflows").glob("*.yml"))
        for line in file.read_text().splitlines()
        if re.match(r"\s*(- )?uses:", line)
    ]
    assert len(used) >= 26
    for name, line in used:
        assert re.fullmatch(r"(- )?uses: [\w.-]+/[\w./-]+@[0-9a-f]{40} # v\d+\.\d+(\.\d+)?", line), (
            name, line,
        )  # fmt: skip
