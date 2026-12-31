"""Whether MarkX's emails can be seen to be genuine (D-197).

Whoever receives an email looks at three lines that stand at the sender's domain:

* **SPF** (RFC 7208): one line of kind TXT that names the mail service which may send for the domain.
* **DKIM** (RFC 6376): the key with which that service signs each email, at `NAME._domainkey.DOMAIN`.
  Only the service knows NAME; where it is always the same it stands below, else it is entered with
  the other settings (`MARKX_EMAIL_DKIM`).
* **DMARC** (RFC 7489): what to do with an email that shows neither, at `_dmarc.DOMAIN`.

Without them many inboxes take an email for spam or refuse it. MarkX looks at them itself, as
everybody can, and names the line that is missing: on the page "Before real customers", in an alarm,
and behind the test email. A line is looked at with the server's own way of asking for names; no
other service is told anything.
"""

from __future__ import annotations

import re
import secrets
import socket
import struct
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from markx.core.addresses import own_name
from markx.core.config import Config, get_config

# One look may take so long, all lines together; then it is "could not be seen".
SECONDS = 4.0
# What was seen is kept so long: the page and the watch ask again and again.
KEEP_SECONDS = 10 * 60
_TXT = 16


@dataclass(frozen=True, slots=True)
class Service:
    """What a mail service always writes in the same way."""

    # In the name of its mail server.
    server: str
    # What the SPF line has to name.
    include: str
    # Before the domain, where the SPF line stands, when not at the domain itself.
    at: str = ""
    # The names of its DKIM lines, when they are the same for everybody.
    dkim: tuple[str, ...] = ()


# Only what the services' own pages say (looked up on 31 December 2026). For any other one the
# settings say it.
SERVICES = (
    Service(".gmail.com", "_spf.google.com", dkim=("google",)),
    Service(".amazonaws.com", "amazonses.com"),
    Service(".resend.com", "amazonses.com", at="send.", dkim=("resend",)),
)


@dataclass(frozen=True, slots=True)
class Look:
    """`missing`: the lines that are not there, each as it has to be written. `unseen`: true when
    the names could not be asked for, so that nothing is known. `unnamed`: true when nobody has
    said how the service calls its DKIM lines."""

    missing: tuple[str, ...] = ()
    unseen: bool = False
    unnamed: bool = False

    @property
    def yes(self) -> bool | None:
        if self.missing:
            return False
        return None if self.unseen or self.unnamed else True


class CannotAsk(Exception):
    """No answer, or none that says something."""


# ---------------------------------------------------------------- asking for a name


def _resolver() -> str:
    """The name server of this machine, as every other program uses it."""
    try:
        for line in (
            Path("/etc/resolv.conf").read_text(encoding="ascii", errors="replace").splitlines()
        ):
            words = line.split()
            if len(words) >= 2 and words[0] == "nameserver" and "%" not in words[1]:
                return words[1]
    except OSError:
        pass
    raise CannotAsk("no name server")


def _question(number: int, name: str) -> bytes:
    labels = b"".join(bytes((len(part),)) + part.encode("ascii") for part in name.split("."))
    # One question, and an answer of up to 1232 bytes at once (EDNS, RFC 6891).
    head = struct.pack(">HHHHHH", number, 0x0100, 1, 0, 0, 1)
    return (
        head
        + labels
        + b"\0"
        + struct.pack(">HH", _TXT, 1)
        + b"\0"
        + struct.pack(">HHIH", 41, 1232, 0, 0)
    )


def _behind_name(data: bytes, at: int) -> int:
    while True:
        length = data[at]
        if length & 0xC0:
            return at + 2
        at += 1 + length
        if not length:
            return at


def _texts(number: int, data: bytes) -> list[str]:
    """The TXT lines of an answer; none when the name does not exist."""
    try:
        got, flags, questions, answers = struct.unpack(">HHHH", data[:8])
        result = flags & 0xF
        if got != number or not flags & 0x8000 or result not in (0, 3):
            raise CannotAsk(f"answer {result}")
        at = 12
        for _ in range(questions):
            at = _behind_name(data, at) + 4
        found = []
        for _ in range(answers):
            at = _behind_name(data, at)
            kind, _, _, length = struct.unpack(">HHIH", data[at : at + 10])
            at += 10
            if kind == _TXT:
                inside, text = data[at : at + length], b""
                while inside:
                    text += inside[1 : 1 + inside[0]]
                    inside = inside[1 + inside[0] :]
                found.append(text.decode("utf-8", errors="replace"))
            at += length
        return found
    except (struct.error, IndexError) as exc:
        raise CannotAsk("an answer that cannot be read") from exc


def _exactly(sock: socket.socket, count: int) -> bytes:
    data = b""
    while len(data) < count:
        more = sock.recv(count - len(data))
        if not more:
            raise CannotAsk("the answer broke off")
        data += more
    return data


def txt(name: str, until: float, *, server: str | None = None, port: int = 53) -> list[str]:
    """Every TXT line at `name`; CNAME lines are followed by the name server."""
    where = server or _resolver()
    family = socket.AF_INET6 if ":" in where else socket.AF_INET
    number = secrets.randbelow(65536)
    question = _question(number, name)
    try:
        for attempt in range(2):
            left = until - time.monotonic()
            if left <= 0:
                break
            with socket.socket(family, socket.SOCK_DGRAM) as asked:
                asked.settimeout(left if attempt else left / 2)
                asked.connect((where, port))
                asked.send(question)
                try:
                    data = asked.recv(65535)
                except TimeoutError:
                    continue
            if data[2:3] and data[2] & 0x02:  # it was cut short: once more, over TCP
                with socket.create_connection(
                    (where, port), timeout=max(until - time.monotonic(), 0.1)
                ) as line:
                    line.sendall(struct.pack(">H", len(question)) + question)
                    data = _exactly(line, struct.unpack(">H", _exactly(line, 2))[0])
            return _texts(number, data)
    except OSError as exc:
        raise CannotAsk(type(exc).__name__) from exc
    raise CannotAsk("no answer in time")


# ---------------------------------------------------------------- the three lines

Ask = Callable[[str, float], list[str]]


def sender_domain(config: Config) -> str | None:
    """The domain MarkX sends from, when it is the site's own; else there is nothing to look at."""
    host = (urlsplit(config.public_origin).hostname or "").removeprefix("www.")
    sender = (config.email_address or "").rpartition("@")[2].lower()
    if not (config.email_on and own_name(host) and sender):
        return None
    return sender if sender == host or host.endswith(f".{sender}") else None


def _names_the_service(line: str, include: str | None) -> bool:
    # "+" is what stands before a word that has no sign (RFC 7208, 4.6.2).
    return include is None or f"include:{include}" in [
        word.removeprefix("+") for word in line.lower().split()
    ]


def _one_spf_line(there: list[str], include: str | None) -> str:
    """The one line that has to stand there: who sends for this name today stays in it. A second
    line beside the first would stop both (RFC 7208, 4.5)."""
    words: list[str] = []
    end = "~all"
    for line in there:
        for word in line.split()[1:]:
            # "redirect" counts only where no "all" stands (6.1): as "include" it says the same.
            word = re.sub(r"(?i)^redirect=", "include:", word)
            if word.lower().lstrip("+-~?") == "all":
                end = word
            elif word.lower() not in [w.lower() for w in words]:
                words.append(word)
    if not _names_the_service(" ".join(words), include):
        words.append(f"include:{include}")
    return " ".join(["v=spf1", *(words or ["…"]), end])


def look(config: Config, domain: str, ask: Ask = txt) -> Look:
    service = next(
        (one for one in SERVICES if (config.email_smtp_server or "").endswith(one.server)), None
    )
    until = time.monotonic() + SECONDS
    missing: list[str] = []
    unseen = False

    def lines(name: str, begins: str) -> list[str] | None:
        nonlocal unseen
        try:
            return [
                line
                for line in ask(name, until)
                if line.lower().replace(" ", "").startswith(begins)
            ]
        except CannotAsk:
            unseen = True
            return None

    include = config.email_spf_include or (service.include if service else None)
    at = f"{config.email_spf_at}." if config.email_spf_at else (service.at if service else "")
    spf = lines(f"{at}{domain}", "v=spf1")
    # Two of them count as none (RFC 7208, 4.5).
    if spf is not None and not (len(spf) == 1 and _names_the_service(spf[0], include)):
        missing.append(f'SPF: {at}{domain} TXT "{_one_spf_line(spf, include)}"')

    names = config.email_dkim_names or (service.dkim if service else ())
    for name in names:
        key = lines(f"{name}._domainkey.{domain}", "")
        # "p=" with nothing behind it says that the key is taken back.
        if key is not None and not any(
            part.strip().startswith("p=") and len(part.strip()) > 2
            for line in key
            for part in line.split(";")
        ):
            missing.append(f"DKIM: {name}._domainkey.{domain}")

    policy = lines(f"_dmarc.{domain}", "v=dmarc1")
    if policy is not None and not (len(policy) == 1 and "p=" in policy[0].lower().replace(" ", "")):
        missing.append(f'DMARC: _dmarc.{domain} TXT "v=DMARC1; p=none"')
    return Look(tuple(missing), unseen, unnamed=not names)


_kept: dict[tuple[object, ...], tuple[float, Look]] = {}
_lock = threading.Lock()


def now(*, fresh: bool = False) -> Look | None:
    """What stands there now, or a few minutes ago; None when MarkX does not send from its own
    domain, and so has nothing to look at."""
    config = get_config()
    domain = sender_domain(config)
    if domain is None:
        return None
    key = (
        domain, config.email_smtp_server, config.email_spf_include, config.email_spf_at,
        config.email_dkim_names,
    )  # fmt: skip
    with _lock:
        kept = _kept.get(key)
        if kept is not None and not fresh and time.monotonic() - kept[0] < KEEP_SECONDS:
            return kept[1]
    found = look(config, domain)
    with _lock:
        _kept.clear()
        # What could not be seen is asked for again the next time.
        if not found.unseen:
            _kept[key] = (time.monotonic(), found)
    return found
