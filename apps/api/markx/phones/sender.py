"""Handing one message to the browser maker's service, which wakes the phone (D-203).

Standard library, HTTPS, a short time, no redirects, one try for each call. The address comes from
a browser, so it is only ever one of the services below (`is_known`): MarkX's server calls nothing
that somebody typed. No log and no error names the address or the words.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from time import monotonic
from typing import Any, Protocol
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.asymmetric import ec

from markx.core.config import get_config
from markx.notifications.push import _is_timeout, _lost_after_sending
from markx.notifications.sms import RedirectRefused, Transport, UrllibTransport
from markx.phones import crypto

logger = logging.getLogger("markx.phones.sender")

# The services of the browsers there are: Chrome, Samsung, Edge and Opera on Android (Google),
# Firefox (Mozilla), Safari and every browser of an iPhone (Apple), Edge on Windows (Microsoft).
# PROVISIONAL (P-203-1): a browser with another service is told that it cannot be done there.
HOSTS = frozenset({"fcm.googleapis.com", "jmt17.google.com", "updates.push.services.mozilla.com"})
HOSTS_BELOW = (".push.services.mozilla.com", ".push.apple.com", ".notify.windows.com")

SIGNED_FOR = timedelta(hours=12)
# A service that gave no answer in time is left alone for a minute, so that the messages for all the
# others do not wait for it, one by one (PROVISIONAL P-203-4).
LEFT_ALONE_FOR = 60.0
_silent: dict[str, float] = {}


class PhoneErrorCode(StrEnum):
    GONE = "phone_gone"  # 404, 410: the browser was removed, or its owner said no there
    NOT_SIGNED = (
        "phone_signature_refused"  # 401, 403: the fault is on this side, such as a wrong clock
    )
    REFUSED = "phone_refused"  # another 4xx
    RATE_LIMITED = "rate_limited"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    CONNECTION_FAILED = "connection_failed"
    TIMEOUT = "timeout"  # it may have been taken
    CONNECTION_LOST = "connection_lost"  # it may have been taken


# The phone takes nothing from MarkX any more: it is forgotten. Not when a signature is refused: a
# phone that said yes to another key is left out before (`service.of_account`), so then something is
# wrong here, and every phone would go.
FORGET = frozenset({PhoneErrorCode.GONE})
# It certainly did not go out, and nothing was wrong with the message: later once more.
AGAIN = frozenset(
    {
        PhoneErrorCode.RATE_LIMITED,
        PhoneErrorCode.PROVIDER_UNAVAILABLE,
        PhoneErrorCode.CONNECTION_FAILED,
        PhoneErrorCode.NOT_SIGNED,
    }
)
# The phone may have it: never a second time, there or anywhere else. (One tag shows a message once
# only as long as the first still stands on the screen.)
PERHAPS = frozenset({PhoneErrorCode.TIMEOUT, PhoneErrorCode.CONNECTION_LOST})


class PhoneSendError(Exception):
    def __init__(self, code: PhoneErrorCode) -> None:
        super().__init__(code.value)
        self.code = code


@dataclass(frozen=True, slots=True)
class Address:
    """Where one phone is reached, and what messages to it are encrypted with."""

    endpoint: str
    point: bytes
    secret: bytes


@dataclass(frozen=True, slots=True)
class Message:
    title: str
    body: str
    # A path of this site, which opens when it is pressed.
    path: str
    language: str
    # What has the same tag takes the place of what still stands on the screen.
    tag: str
    # How long the service keeps it for a phone that is switched off.
    lives: timedelta = timedelta(days=1)
    urgent: bool = False

    def as_json(self) -> dict[str, str]:
        return {
            "title": self.title, "body": self.body, "path": self.path, "lang": self.language,
            "tag": self.tag,
        }  # fmt: skip


class PhoneSender(Protocol):
    def send(self, to: Address, message: Message) -> None: ...


def is_known(endpoint: str) -> bool:
    """Whether this is an address at one of the services, written plainly."""
    if len(endpoint) > 1024 or not endpoint.isascii() or any(c.isspace() for c in endpoint):
        return False
    try:
        parts = urlsplit(endpoint)
        port = parts.port
    except ValueError:
        return False
    host = parts.netloc.lower()
    return (
        parts.scheme == "https"
        and port in (None, 443)
        and "@" not in host
        and "\\" not in endpoint
        and (host in HOSTS or (host.endswith(HOSTS_BELOW) and ":" not in host))
        and len(parts.path) > 1
    )


def _shorter(message: Message) -> bytes:
    """The words as the phone gets them. A phone shows a few lines; what is longer than one message
    may be loses its end, at a word."""
    said = message.as_json()
    raw = json.dumps(said, ensure_ascii=False).encode()
    while len(raw) > crypto.MOST_BYTES:
        body = said["body"]
        cut = body[: max(len(body) * 3 // 4, 1)].rsplit(" ", 1)[0]
        if cut == body or len(body) < 20:
            raise ValueError("too long for a message to a phone")
        said["body"] = cut.rstrip("…") + "…"
        raw = json.dumps(said, ensure_ascii=False).encode()
    return raw


def _status(status: int) -> PhoneErrorCode | None:
    if 200 <= status < 300:
        return None
    if status in (404, 410):
        return PhoneErrorCode.GONE
    if status in (401, 403):
        return PhoneErrorCode.NOT_SIGNED
    if status == 429:
        return PhoneErrorCode.RATE_LIMITED
    if status >= 500:
        return PhoneErrorCode.PROVIDER_UNAVAILABLE
    return PhoneErrorCode.REFUSED


class WebPushSender:
    provider = "web_push"

    def __init__(
        self, *, key: ec.EllipticCurvePrivateKey, subject: str, timeout_seconds: float,
        transport: Transport | None = None,
    ) -> None:  # fmt: skip
        self._key = key
        self._subject = subject
        self._timeout = timeout_seconds
        self._transport: Transport = transport or UrllibTransport()

    def __repr__(self) -> str:  # never the key
        return "WebPushSender()"

    def send(self, to: Address, message: Message) -> None:
        if not is_known(to.endpoint):
            raise PhoneSendError(PhoneErrorCode.GONE)
        place = urlsplit(to.endpoint)
        if _silent.get(place.netloc, 0) > monotonic():
            raise PhoneSendError(PhoneErrorCode.CONNECTION_FAILED)
        body = crypto.encrypt(_shorter(message), point=to.point, secret=to.secret)
        headers = {
            "Authorization": crypto.authorization(
                self._key, audience=f"https://{place.netloc}", subject=self._subject,
                until=datetime.now(UTC) + SIGNED_FOR,
            ),
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(max(int(message.lives.total_seconds()), 0)),
            "Urgency": "high" if message.urgent else "normal",
            "User-Agent": "Web-Push/1",
        }  # fmt: skip
        try:
            status, _ = self._transport(to.endpoint, headers, body, self._timeout)
        except RedirectRefused as exc:
            raise self._fail(PhoneErrorCode.REFUSED) from exc
        except Exception as exc:
            code = (
                PhoneErrorCode.TIMEOUT
                if _is_timeout(exc)
                else PhoneErrorCode.CONNECTION_LOST
                if _lost_after_sending(exc)
                else PhoneErrorCode.CONNECTION_FAILED
            )
            _silent[place.netloc] = monotonic() + LEFT_ALONE_FOR
            raise self._fail(code) from exc
        failed = _status(status)
        if failed is not None:
            raise self._fail(failed)

    def _fail(self, code: PhoneErrorCode) -> PhoneSendError:
        logger.info("a phone did not take a message", extra={"phone_error": code.value})
        return PhoneSendError(code)


class FakePhoneSender:
    """For a laptop and the tests only: writes the message to a file."""

    provider = "fake"

    def __init__(self, outbox: Path) -> None:
        self._outbox = outbox

    def send(self, to: Address, message: Message) -> None:
        self._outbox.parent.mkdir(parents=True, exist_ok=True)
        said = {
            "endpoint": to.endpoint, **json.loads(_shorter(message)),
            "ttl": int(message.lives.total_seconds()), "urgent": message.urgent,
        }  # fmt: skip
        with self._outbox.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(said, ensure_ascii=False) + "\n")


def dev_phone_outbox_path() -> Path:
    return get_config().storage_dir / "dev" / "phone-outbox.jsonl"


def read_dev_phone_outbox() -> list[dict[str, Any]]:
    path = dev_phone_outbox_path()
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def get_key() -> ec.EllipticCurvePrivateKey | None:
    """The server's key, or None where no news go to phones."""
    config = get_config()
    if config.phone_provider == "web_push":
        assert config.push_key is not None
        return crypto.server_key(crypto.unb64(config.push_key.get_secret_value().rstrip("=")))
    if config.phone_provider == "fake" and not config.is_real_environment:
        return crypto.server_key(b"a laptop's own key, no secret!!!")
    return None


def get_phone_sender() -> PhoneSender | None:
    config = get_config()
    key = get_key()
    if key is None:
        return None
    if config.phone_provider == "fake":
        return FakePhoneSender(dev_phone_outbox_path())
    return WebPushSender(
        key=key, subject=config.public_origin, timeout_seconds=config.phone_push_timeout_seconds
    )
