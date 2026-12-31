"""A stand-in for the mail server MarkX hands its email to (D-122).

It speaks what an ordinary mail provider's submission server speaks, and no
more: a greeting, EHLO, STARTTLS (or TLS from the first byte), signing in with
AUTH PLAIN or LOGIN, MAIL, RCPT, DATA and QUIT. It keeps every email it takes,
never sends one on, and refuses what a real one refuses: signing in or
sending without encryption, a wrong password, another sender's address.
Standard library only (and `cryptography`, which MarkX has, for the
certificate):

    python smtp.py --listen 127.0.0.1:2587 --address a@b.example --password-file F \\
        --certificate-dir DIR --mail-dir DIR

writes `certificate.pem` (give it to the program under test as
SSL_CERT_FILE) and one `.eml` file per email. With `--certificate FILE --key
FILE` instead of `--certificate-dir`, it uses those and needs the standard
library only (the production rehearsal). NEVER for a real server.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import ipaddress
import socket
import socketserver
import ssl
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from pathlib import Path
from typing import Any

# What a step answers instead of its usual answer: a reply line, or one of these.
HANG_UP = "HANG UP"  # close the connection without a word
SAY_NOTHING = "SAY NOTHING"  # keep the connection open and never answer


def make_certificate(
    directory: Path, host: str = "localhost", *, days: int = 30
) -> tuple[Path, Path]:
    """A certificate for `host` and 127.0.0.1 that signs itself, and its key. It ends in
    so many `days`; fewer than none: it has ended."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    directory.mkdir(parents=True, exist_ok=True)
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=5))
        .not_valid_after(now + timedelta(days=days))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName(host), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    certificate_file, key_file = directory / "certificate.pem", directory / "key.pem"
    certificate_file.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return certificate_file, key_file


@dataclass(frozen=True, slots=True)
class Taken:
    """One email the stand-in took."""

    sender: str
    recipient: str
    raw: bytes

    @property
    def message(self) -> EmailMessage:
        return BytesParser(policy=policy.default).parsebytes(self.raw)  # type: ignore[return-value]

    def part(self, kind: str) -> str:
        body = self.message.get_body(preferencelist=(kind,))
        assert body is not None, f"no {kind} part"
        return str(body.get_content())


@dataclass
class SmtpStandIn:
    address: str
    password: str
    certificate: Path
    key: Path
    implicit_tls: bool = False
    offer_starttls: bool = True
    # A mail service's own sign-in name (D-197); a mailbox signs in with its address.
    user: str | None = None
    # A careless server: it offers signing in, and takes everything, in the
    # clear as well. What MarkX must never use, however willing it is.
    takes_all_in_the_clear: bool = False
    mail_dir: Path | None = None
    # The ways of signing in it lists; none at all with an empty text.
    sign_in_ways: str = "LOGIN PLAIN"
    # One answer instead of the usual one, by step: CONNECT, EHLO, STARTTLS,
    # AUTH, MAIL, RCPT, DATA (the command) and MESSAGE (after the email itself).
    answers: dict[str, str] = field(default_factory=dict)
    # The same for one recipient only, from RCPT on.
    answers_for: dict[str, dict[str, str]] = field(default_factory=dict)
    # It closes the connection right after answering one of these steps.
    hang_up_after: set[str] = field(default_factory=set)
    # It answers letter by letter, waiting this long after each.
    seconds_per_letter: float = 0
    taken: list[Taken] = field(default_factory=list)
    # Every command, with nothing secret in it: "AUTH PLAIN", never the password.
    commands: list[str] = field(default_factory=list)
    connections: int = 0
    port: int = 0

    def start(self, host: str = "127.0.0.1", port: int = 0) -> int:
        self._tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self._tls.load_cert_chain(self.certificate, self.key)
        standin = self

        class Handler(_Conversation):
            state = standin

        self._server = _Server((host, port), Handler)
        self.port = int(self._server.server_address[1])
        threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()
        return self.port

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def keep(self, email: Taken) -> None:
        self.taken.append(email)
        if self.mail_dir is not None:
            self.mail_dir.mkdir(parents=True, exist_ok=True)
            # Written under another name first: a reader never sees half of it.
            partial = self.mail_dir / f"{len(self.taken):04d}.partial"
            partial.write_bytes(email.raw)
            partial.rename(partial.with_suffix(".eml"))


class _Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        """A client that hangs up in the middle is part of the tests."""


class _HungUp(Exception):
    pass


class _Conversation(socketserver.BaseRequestHandler):
    state: SmtpStandIn

    def handle(self) -> None:
        self.state.connections += 1
        self.encrypted = False
        self.signed_in = False
        self.sender: str | None = None
        self.recipient: str | None = None
        self.named = ""  # the recipient this conversation is about
        self._reader: Any = None
        try:
            if self.state.implicit_tls:
                self._encrypt()
            self._open()
            self._answer("CONNECT", "220 stand-in ready")
            while True:
                line = self._line()
                verb, _, rest = line.partition(" ")
                step = getattr(self, f"_do_{verb.lower()}", None)
                if step is None:
                    self._say("502 5.5.1 command not known")
                else:
                    step(rest)
        except (OSError, _HungUp):
            pass
        finally:
            # The encrypted socket replaced the one `socketserver` closes.
            if self._reader is not None:
                self._reader.close()
            self.request.close()

    # -- the wire

    def _open(self) -> None:
        if self._reader is not None:
            self._reader.close()
        self._reader = self.request.makefile("rb")

    def _encrypt(self) -> None:
        self.request = self.state._tls.wrap_socket(self.request, server_side=True)
        self.encrypted = True

    def _line(self) -> str:
        raw = self._reader.readline(65536)
        if not raw:
            raise _HungUp
        return raw.decode("utf-8", "replace").rstrip("\r\n")

    def _say(self, text: str) -> None:
        said = text.encode() + b"\r\n"
        if not self.state.seconds_per_letter:
            self.request.sendall(said)
            return
        for letter in said:
            self.request.sendall(bytes([letter]))
            time.sleep(self.state.seconds_per_letter)

    def _hang_up(self) -> None:
        # Both directions, so the other side notices at once.
        with contextlib.suppress(OSError):
            self.request.shutdown(socket.SHUT_RDWR)
        raise _HungUp

    def _answer(self, step: str, usual: str) -> bool:
        """The usual answer, or the one the test chose. True: the usual one."""
        for_one = self.state.answers_for.get(self.named, {})
        chosen = for_one.get(step, self.state.answers.get(step))
        if chosen == HANG_UP:
            self._hang_up()
        if chosen == SAY_NOTHING:
            self._reader.readline(65536)  # until the other side gives up
            raise _HungUp
        self._say(chosen if chosen is not None else usual)
        if step in self.state.hang_up_after:
            self._hang_up()
        return chosen is None

    def _may_sign_in(self) -> bool:
        return self.encrypted or self.state.takes_all_in_the_clear

    # -- the steps

    def _do_ehlo(self, name: str) -> None:
        self.state.commands.append(f"EHLO {name}")
        features = ["stand-in", "8BITMIME"]
        if self._may_sign_in() and self.state.sign_in_ways:
            features.append(f"AUTH {self.state.sign_in_ways}")
        if not self.encrypted and self.state.offer_starttls:
            features.append("STARTTLS")
        lines = [f"250-{text}" for text in features[:-1]] + [f"250 {features[-1]}"]
        self._answer("EHLO", "\r\n".join(lines))

    def _do_helo(self, name: str) -> None:
        self.state.commands.append(f"HELO {name}")
        self._answer("EHLO", "250 stand-in")

    def _do_starttls(self, _: str) -> None:
        self.state.commands.append("STARTTLS")
        if self._answer("STARTTLS", "220 2.0.0 ready to start TLS"):
            self._encrypt()
            self._open()

    def _do_auth(self, rest: str) -> None:
        method, _, first = rest.partition(" ")
        self.state.commands.append(f"AUTH {method.upper()}")
        if not self._may_sign_in():
            self._say("530 5.7.0 must issue a STARTTLS command first")
            return
        if method.upper() == "PLAIN":
            if not first:
                self._say("334 ")
                first = self._line()
            _, user, password = base64.b64decode(first).decode().split("\0")
        elif method.upper() == "LOGIN":
            if first:
                user = base64.b64decode(first).decode()
            else:
                self._say("334 VXNlcm5hbWU6")
                user = base64.b64decode(self._line()).decode()
            self._say("334 UGFzc3dvcmQ6")
            password = base64.b64decode(self._line()).decode()
        else:
            self._say("504 5.7.4 unrecognized authentication type")
            return
        if (user, password) != (self.state.user or self.state.address, self.state.password):
            self._say("535-5.7.8 Username and Password not accepted.\r\n535 5.7.8 stand-in")
            if "AUTH" in self.state.hang_up_after:
                self._hang_up()
            return
        self.signed_in = self._answer("AUTH", "235 2.7.0 accepted")

    def _do_mail(self, rest: str) -> None:
        self.state.commands.append("MAIL")
        if not self.signed_in:
            self._say("530 5.7.0 authentication required")
            return
        sender = rest.partition("<")[2].partition(">")[0]
        if sender != self.state.address:
            self._say("553 5.7.1 not your address")
        elif self._answer("MAIL", "250 2.1.0 OK"):
            self.sender = sender

    def _do_rcpt(self, rest: str) -> None:
        self.state.commands.append("RCPT")
        self.named = rest.partition("<")[2].partition(">")[0]
        if self.sender is None:
            self._say("503 5.5.1 MAIL first")
        elif self._answer("RCPT", "250 2.1.5 OK"):
            self.recipient = self.named

    def _do_data(self, _: str) -> None:
        self.state.commands.append("DATA")
        if self.recipient is None or self.sender is None:
            self._say("503 5.5.1 RCPT first")
            return
        if not self._answer("DATA", "354 go ahead"):
            return
        lines: list[bytes] = []
        while (line := self._reader.readline()) != b".\r\n":
            if not line:
                raise _HungUp
            lines.append(line[1:] if line.startswith(b"..") else line)
        if self._answer("MESSAGE", "250 2.0.0 OK stand-in took it"):
            self.state.keep(Taken(self.sender, self.recipient, b"".join(lines)))
        self.sender = self.recipient = None

    def _do_rset(self, _: str) -> None:
        self.sender = self.recipient = None
        self._say("250 2.0.0 OK")

    def _do_noop(self, _: str) -> None:
        self._say("250 2.0.0 OK")

    def _do_quit(self, _: str) -> None:
        self.state.commands.append("QUIT")
        self._say("221 2.0.0 bye")
        raise _HungUp


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--listen", default="127.0.0.1:2587")
    parser.add_argument("--address", required=True)
    parser.add_argument("--password-file", type=Path, required=True)
    certificates = parser.add_mutually_exclusive_group(required=True)
    certificates.add_argument("--certificate-dir", type=Path)
    certificates.add_argument("--certificate", type=Path)
    parser.add_argument("--key", type=Path)
    parser.add_argument("--mail-dir", type=Path, required=True)
    parser.add_argument("--implicit-tls", action="store_true")
    options = parser.parse_args()
    if (options.certificate is None) != (options.key is None):
        parser.error("--certificate and --key go together")
    host, _, port = options.listen.rpartition(":")
    if options.certificate is not None:
        certificate, key = options.certificate, options.key
    else:
        certificate, key = make_certificate(options.certificate_dir)
    standin = SmtpStandIn(
        address=options.address,
        password=options.password_file.read_text().strip(),
        certificate=certificate,
        key=key,
        implicit_tls=options.implicit_tls,
        mail_dir=options.mail_dir,
    )
    standin.start(host, int(port))
    print(f"mail stand-in on {host}:{standin.port}", flush=True)  # noqa: T201
    threading.Event().wait()


if __name__ == "__main__":
    main()
