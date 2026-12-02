"""Google Cloud Storage over its JSON API, as the server's own identity (D-111).

On the Google Cloud server MarkX keeps its files and its backup sets in
Google Cloud Storage, signed in as the virtual machine's OWN service account:
an access token from the Compute Engine metadata server, renewed before it
runs out. There is no key anywhere: none in a file, an environment variable,
an image or Git, and the settings refuse one (`markx/core/config.py`,
`markx/backup/config.py`). What the account may do is set on each bucket by
the founder's architect, in Google Cloud; MarkX checks the parts that matter
(a backup bucket's retention, and that the server cannot delete from it, in
`markx/backup/destination.py`).

This is the only way in. There is deliberately no fallback to Google's own
credential search (GOOGLE_APPLICATION_CREDENTIALS, gcloud's files, a key
file): MarkX never picks up credentials that were not made for it (AGENTS.md
section 2). On staging and production the metadata server's address and the
storage API's address are fixed to Google's own; only a laptop and the tests
point them at a stand-in (`tests/standins/gcs.py`).

The requests are Google's documented JSON API: object metadata and media
(`/storage/v1/b/{bucket}/o/{object}`, `?alt=media`), listing, deleting, the
bucket's own settings, `iam/testPermissions`, and the two upload kinds
(`uploadType=multipart` for a file in memory, `uploadType=resumable` in
pieces for a file on disk). A failure is a `GCSError` that carries the HTTP
status and Google's own reason word ("notFound", "forbidden",
"retentionPolicyNotMet", "conditionNotMet"...) and nothing else: never a
token, an upload session's address, a bucket or an object name.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import threading
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote, urlencode, urlsplit

import urllib3
from urllib3.exceptions import HTTPError as Urllib3Error
from urllib3.exceptions import NewConnectionError
from urllib3.exceptions import TimeoutError as Urllib3Timeout

GOOGLE_STORAGE_API = "https://storage.googleapis.com"
# The Compute Engine metadata server, by its fixed link-local address (no DNS).
GOOGLE_METADATA_SERVER = "http://169.254.169.254"
_TOKEN_PATH = "/computeMetadata/v1/instance/service-accounts/default/token"  # noqa: S105 (a path)
# A token is renewed this long before Google says it runs out.
_TOKEN_MARGIN_SECONDS = 300
# JSON answers are small; never read an unbounded body.
_MAX_JSON_BYTES = 4 * 1024 * 1024
# A file on disk goes up in pieces of this size: a multiple of 256 KiB, as
# resumable uploads require, and the most of it held in memory at once.
UPLOAD_CHUNK_BYTES = 8 * 1024 * 1024
_CHUNK_UNIT = 256 * 1024
_REASON = re.compile(r"[A-Za-z0-9_]{1,48}")
_DEFAULT_REASONS = {
    400: "badRequest",
    401: "unauthorized",
    403: "forbidden",
    404: "notFound",
    408: "requestTimeout",
    409: "conflict",
    412: "conditionNotMet",
    413: "tooLarge",
    429: "rateLimitExceeded",
}


class GCSError(Exception):
    """Google Cloud Storage refused or failed a request. `status` is 0 when
    no answer came at all (unreachable, timed out)."""

    def __init__(self, status: int, reason: str) -> None:
        super().__init__(f"{status}:{reason}")
        self.status = status
        self.reason = reason

    @property
    def retryable(self) -> bool:
        return self.status in (0, 408, 429) or self.status >= 500


class GCSNotFound(GCSError):
    """The object (or the bucket) is not there."""


@dataclass(frozen=True, slots=True)
class GCSSettings:
    """Where the storage API and the metadata server are. Google's own on a
    real server; a stand-in's on a laptop and in the tests."""

    api_url: str = GOOGLE_STORAGE_API
    metadata_url: str = GOOGLE_METADATA_SERVER
    connect_timeout: float = 5.0
    read_timeout: float = 15.0
    # Retries of a request that may safely be sent again (reads, deletes,
    # a piece of an upload), on top of the first try.
    retries: int = 1


class TokenSource(Protocol):
    def token(self) -> str: ...

    def forget(self) -> None: ...


class MetadataTokenSource:
    """Access tokens of the machine's own service account, from the metadata
    server, kept until five minutes before they run out. Thread-safe."""

    def __init__(
        self, metadata_url: str, http: urllib3.PoolManager, timeout: urllib3.Timeout
    ) -> None:
        self._url = metadata_url.rstrip("/") + _TOKEN_PATH
        self._http = http
        self._timeout = timeout
        self._lock = threading.Lock()
        self._token: str | None = None
        self._renew_at = 0.0

    def __repr__(self) -> str:  # the token never reaches a log
        return "MetadataTokenSource(token='**********')"

    def token(self) -> str:
        with self._lock:
            if self._token is not None and time.monotonic() < self._renew_at:
                return self._token
            token, lifetime = self._fetch()
            self._token = token
            self._renew_at = time.monotonic() + max(lifetime - _TOKEN_MARGIN_SECONDS, 0)
            return token

    def forget(self) -> None:
        with self._lock:
            self._token = None

    def _fetch(self) -> tuple[str, int]:
        try:
            response = self._http.request(
                "GET", self._url, headers={"Metadata-Flavor": "Google"},
                timeout=self._timeout, retries=False, redirect=False,
            )  # fmt: skip
        except NewConnectionError:  # urllib3 counts a refused connection as a timeout
            raise GCSError(0, "metadataServerUnreachable") from None
        except Urllib3Timeout:
            raise GCSError(0, "metadataServerTimeout") from None
        except Urllib3Error:
            raise GCSError(0, "metadataServerUnreachable") from None
        # Only Google's metadata server answers with this header; anything
        # else at that address is not asked twice and never trusted.
        if response.status != 200 or response.headers.get("Metadata-Flavor") != "Google":
            raise GCSError(response.status, "metadataServerRefused")
        try:
            answer = json.loads(response.data[:_MAX_JSON_BYTES])
            token = answer["access_token"]
            lifetime = int(answer["expires_in"])
        except (ValueError, KeyError, TypeError):
            raise GCSError(response.status, "metadataServerAnswerUnreadable") from None
        if not isinstance(token, str) or not re.fullmatch(r"[\x21-\x7e]{8,4096}", token):
            raise GCSError(response.status, "metadataServerAnswerUnreadable")
        return token, lifetime


def md5_base64(data: bytes) -> str:
    return base64.b64encode(hashlib.md5(data, usedforsecurity=False).digest()).decode("ascii")


def goog_hashes(headers: Mapping[str, str]) -> dict[str, str]:
    """`x-goog-hash: crc32c=…,md5=…` as {"crc32c": …, "md5": …} (base64)."""
    found: dict[str, str] = {}
    for part in (headers.get("x-goog-hash") or "").split(","):
        name, _, value = part.strip().partition("=")
        if name and value:
            found[name.lower()] = value
    return found


def parse_time(value: object) -> datetime | None:
    """An RFC 3339 time as Google writes it ("2026-12-01T21:09:30.207Z")."""
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _reason_of(status: int, body: bytes) -> str:
    try:
        error = json.loads(body[:_MAX_JSON_BYTES]).get("error", {})
        errors = error.get("errors") or [{}]
        reason = str(errors[0].get("reason") or error.get("status") or "")
    except (ValueError, AttributeError, TypeError, IndexError):
        reason = ""
    if not _REASON.fullmatch(reason):
        reason = _DEFAULT_REASONS.get(status, "backendError" if status >= 500 else "error")
    return reason


def _error(status: int, body: bytes) -> GCSError:
    reason = _reason_of(status, body)
    return GCSNotFound(status, reason) if status == 404 else GCSError(status, reason)


class GCSClient:
    """One connection pool and one token source for every bucket MarkX uses."""

    def __init__(
        self,
        settings: GCSSettings,
        *,
        http: urllib3.PoolManager | None = None,
        tokens: TokenSource | None = None,
    ) -> None:
        self._settings = settings
        self._api = settings.api_url.rstrip("/")
        self._timeout = urllib3.Timeout(
            connect=settings.connect_timeout, read=settings.read_timeout
        )
        # No proxy, no redirect, no retries of urllib3's own: this client
        # decides what is sent again, and never follows Google elsewhere.
        self._http = http or urllib3.PoolManager(num_pools=4, maxsize=10, retries=False)
        self._tokens = tokens or MetadataTokenSource(
            settings.metadata_url, self._http, self._timeout
        )

    def __repr__(self) -> str:
        return f"GCSClient(api_url={self._api!r})"

    @property
    def api_url(self) -> str:
        return self._api

    def close(self) -> None:
        self._http.clear()

    # -- the one way a request is sent ------------------------------------------------

    def _request(
        self,
        method: str,
        url: str,
        *,
        body: bytes | None = None,
        headers: Mapping[str, str] | None = None,
        anonymous: bool = False,
        idempotent: bool = True,
        preload: bool = True,
        expect: tuple[int, ...] = (200,),
    ) -> urllib3.BaseHTTPResponse:
        attempts = 1 + (self._settings.retries if idempotent else 0)
        refreshed = False
        attempt = 0
        while True:
            sent = dict(headers or {})
            if not anonymous:
                sent["Authorization"] = f"Bearer {self._tokens.token()}"
            try:
                response = self._http.request(
                    method, url, body=body, headers=sent, timeout=self._timeout,
                    retries=False, redirect=False, preload_content=preload,
                )  # fmt: skip
            except NewConnectionError:  # urllib3 counts a refused connection as a timeout
                error = GCSError(0, "unreachable")
            except Urllib3Timeout:
                error = GCSError(0, "timeout")
            except Urllib3Error:
                error = GCSError(0, "unreachable")
            else:
                if response.status in expect:
                    return response
                if preload:
                    answer = response.data or b""
                else:
                    try:
                        answer = response.read(_MAX_JSON_BYTES)
                    except Urllib3Error:
                        answer = b""
                    finally:
                        response.release_conn()
                if response.status == 401 and not anonymous and not refreshed:
                    # An expired token is renewed once; the request was not served.
                    self._tokens.forget()
                    refreshed = True
                    continue
                error = _error(int(response.status), answer)
            attempt += 1
            if not error.retryable or attempt >= attempts:
                raise error
            time.sleep(min(0.25 * attempt, 2.0))

    def _json(self, response: urllib3.BaseHTTPResponse) -> dict[str, Any]:
        try:
            answer = json.loads(response.data[:_MAX_JSON_BYTES])
        except ValueError:
            raise GCSError(int(response.status), "answerUnreadable") from None
        if not isinstance(answer, dict):
            raise GCSError(int(response.status), "answerUnreadable")
        return answer

    def _bucket_url(self, bucket: str, tail: str = "", **query: Any) -> str:
        url = f"{self._api}/storage/v1/b/{quote(bucket, safe='')}{tail}"
        pairs = [(k, v) for k, v in query.items() if v is not None]
        return f"{url}?{urlencode(pairs, doseq=True)}" if pairs else url

    def _object_url(self, bucket: str, name: str, **query: Any) -> str:
        return self._bucket_url(bucket, f"/o/{quote(name, safe='')}", **query)

    # -- objects ----------------------------------------------------------------------

    def get_object(self, bucket: str, name: str, *, generation: str | None = None,
                   anonymous: bool = False) -> dict[str, Any]:  # fmt: skip
        """The object's metadata (size, md5Hash, generation, timeCreated,
        retentionExpirationTime...)."""
        url = self._object_url(bucket, name, generation=generation)
        return self._json(self._request("GET", url, anonymous=anonymous))

    def download(self, bucket: str, name: str, *, max_bytes: int,
                 generation: str | None = None) -> tuple[bytes, dict[str, str]]:  # fmt: skip
        """The object's bytes (at most `max_bytes`, or `GCSError(…, "tooLarge")`)
        and the hashes Google sends with them."""
        response = self.open_media(bucket, name, generation=generation)
        try:
            length = response.headers.get("Content-Length")
            if length is not None and length.isdigit() and int(length) > max_bytes:
                raise GCSError(int(response.status), "tooLarge")
            data = response.read(max_bytes + 1)
        except Urllib3Error:
            raise GCSError(0, "unreachable") from None
        finally:
            response.release_conn()
        if len(data) > max_bytes:
            raise GCSError(int(response.status), "tooLarge")
        return data, goog_hashes(response.headers)

    def open_media(self, bucket: str, name: str, *,
                   generation: str | None = None) -> urllib3.BaseHTTPResponse:  # fmt: skip
        """A streamed answer with the object's bytes. The caller reads it and
        then calls `release_conn()`."""
        url = self._object_url(bucket, name, alt="media", generation=generation)
        return self._request("GET", url, preload=False)

    def insert(
        self,
        bucket: str,
        name: str,
        data: bytes,
        *,
        content_type: str,
        cache_control: str,
        metadata: Mapping[str, str] | None = None,
        if_generation_match: int | None = None,
    ) -> dict[str, Any]:
        """Store bytes held in memory as one object, in one request. Google
        checks the MD5 sent with them and refuses the upload on a mismatch."""
        resource: dict[str, Any] = {
            "name": name, "contentType": content_type, "cacheControl": cache_control,
            "md5Hash": md5_base64(data),
        }  # fmt: skip
        if metadata:
            resource["metadata"] = dict(metadata)
        boundary = f"markx-{secrets.token_hex(16)}"
        body = b"".join(
            [
                f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode(),
                json.dumps(resource).encode(),
                f"\r\n--{boundary}\r\nContent-Type: {content_type}\r\n\r\n".encode(),
                data,
                f"\r\n--{boundary}--\r\n".encode(),
            ]
        )
        url = (
            f"{self._api}/upload/storage/v1/b/{quote(bucket, safe='')}/o?"
            + urlencode({"uploadType": "multipart",
                         **({"ifGenerationMatch": if_generation_match}
                            if if_generation_match is not None else {})})
        )  # fmt: skip
        response = self._request(
            "POST", url, body=body,
            headers={"Content-Type": f"multipart/related; boundary={boundary}"},
            # Sending it again is safe only when it can never overwrite.
            idempotent=if_generation_match == 0,
        )  # fmt: skip
        return self._json(response)

    def upload_file(
        self,
        bucket: str,
        name: str,
        path: Path,
        *,
        content_type: str,
        cache_control: str,
        metadata: Mapping[str, str] | None = None,
        if_generation_match: int | None = None,
        chunk_bytes: int = UPLOAD_CHUNK_BYTES,
    ) -> tuple[dict[str, Any], str]:
        """Store a file from disk with a resumable upload, in pieces of
        `chunk_bytes` (a piece that fails is sent again from where Google
        says it got to). Returns the object's metadata and the MD5 (base64)
        of the bytes read from disk, for the caller to compare with Google's."""
        if chunk_bytes <= 0 or chunk_bytes % _CHUNK_UNIT:
            raise ValueError("a resumable upload's pieces are multiples of 256 KiB")
        size = path.stat().st_size
        resource: dict[str, Any] = {"name": name, "contentType": content_type,
                                    "cacheControl": cache_control}  # fmt: skip
        if metadata:
            resource["metadata"] = dict(metadata)
        query: dict[str, Any] = {"uploadType": "resumable"}
        if if_generation_match is not None:
            query["ifGenerationMatch"] = if_generation_match
        start = self._request(
            "POST",
            f"{self._api}/upload/storage/v1/b/{quote(bucket, safe='')}/o?{urlencode(query)}",
            body=json.dumps(resource).encode(),
            headers={"Content-Type": "application/json; charset=UTF-8",
                     "X-Upload-Content-Type": content_type,
                     "X-Upload-Content-Length": str(size)},
            idempotent=True,  # it only opens a session; nothing is stored yet
        )  # fmt: skip
        session = start.headers.get("Location") or ""
        # The session's address is itself the right to upload: it must lead
        # back to the same storage API, and it is never logged.
        if urlsplit(session).netloc != urlsplit(self._api).netloc:
            raise GCSError(int(start.status), "uploadSessionRefused")
        if size == 0:
            done = self._put_piece(session, b"", 0, 0)
            if done is None:
                raise GCSError(308, "uploadIncomplete")
            return done, md5_base64(b"")
        # The MD5 of exactly the bytes Google accepted, piece after piece.
        md5 = hashlib.md5(usedforsecurity=False)
        with path.open("rb") as handle:
            offset = 0
            while True:
                piece = handle.read(chunk_bytes)
                if not piece:
                    raise GCSError(308, "uploadIncomplete")  # the file shrank
                answer = self._send_piece(session, piece, offset, size)
                md5.update(piece)
                offset += len(piece)
                if answer is not None:
                    if offset != size:
                        raise GCSError(200, "uploadSizeMismatch")
                    return answer, base64.b64encode(md5.digest()).decode("ascii")
                if offset >= size:
                    raise GCSError(308, "uploadIncomplete")

    def _send_piece(
        self, session: str, piece: bytes, offset: int, size: int
    ) -> dict[str, Any] | None:
        """Send one piece; None while Google waits for more (308)."""
        tries = 1 + self._settings.retries
        for attempt in range(tries):
            try:
                return self._put_piece(session, piece, offset, size)
            except GCSError as error:
                if not error.retryable or attempt + 1 >= tries:
                    raise
                # Ask Google how much it has, then carry on from there.
                received = self._upload_offset(session, size)
                if received is None:
                    raise
                if received != offset:
                    raise GCSError(error.status, "uploadOffsetMoved") from None
        return None  # pragma: no cover  (the loop returns or raises)

    def _put_piece(
        self, session: str, piece: bytes, offset: int, size: int
    ) -> dict[str, Any] | None:
        end = offset + len(piece) - 1
        content_range = f"bytes {offset}-{end}/{size}" if piece else f"bytes */{size}"
        try:
            response = self._http.request(
                "PUT", session, body=piece, headers={"Content-Range": content_range},
                timeout=self._timeout, retries=False, redirect=False,
            )  # fmt: skip
        except NewConnectionError:  # urllib3 counts a refused connection as a timeout
            raise GCSError(0, "unreachable") from None
        except Urllib3Timeout:
            raise GCSError(0, "timeout") from None
        except Urllib3Error:
            raise GCSError(0, "unreachable") from None
        if response.status in (200, 201):
            return self._json(response)
        if response.status == 308:
            got = response.headers.get("Range") or ""
            if piece and got != f"bytes=0-{end}":
                raise GCSError(308, "uploadOffsetMoved")
            return None
        raise _error(int(response.status), response.data or b"")

    def _upload_offset(self, session: str, size: int) -> int | None:
        """How many bytes of an unfinished upload Google holds, or None."""
        try:
            response = self._http.request(
                "PUT", session, body=b"", headers={"Content-Range": f"bytes */{size}"},
                timeout=self._timeout, retries=False, redirect=False,
            )  # fmt: skip
        except Urllib3Error:
            return None
        if response.status != 308:
            return None
        got = response.headers.get("Range") or ""
        match = re.fullmatch(r"bytes=0-(\d+)", got)
        return int(match.group(1)) + 1 if match else 0

    def delete(self, bucket: str, name: str, *, generation: str | None = None) -> None:
        self._request("DELETE", self._object_url(bucket, name, generation=generation),
                      expect=(200, 204))  # fmt: skip

    def list_objects(
        self,
        bucket: str,
        *,
        prefix: str = "",
        versions: bool = False,
        max_results: int = 1000,
        anonymous: bool = False,
        first_page_only: bool = False,
    ) -> Iterator[dict[str, Any]]:
        token: str | None = None
        while True:
            url = self._bucket_url(
                bucket, "/o", prefix=prefix or None, maxResults=max_results, pageToken=token,
                versions="true" if versions else None,
            )  # fmt: skip
            page = self._json(self._request("GET", url, anonymous=anonymous))
            items = page.get("items") or []
            if not isinstance(items, list):
                raise GCSError(200, "answerUnreadable")
            yield from (item for item in items if isinstance(item, dict))
            token = page.get("nextPageToken")
            if first_page_only or not isinstance(token, str) or not token:
                return

    # -- buckets ----------------------------------------------------------------------

    def get_bucket(self, bucket: str, *, fields: str | None = None) -> dict[str, Any]:
        """The bucket's own settings (this needs storage.buckets.get)."""
        return self._json(self._request("GET", self._bucket_url(bucket, fields=fields)))

    def test_permissions(self, bucket: str, permissions: list[str]) -> set[str]:
        """Which of `permissions` this machine's account holds on the bucket."""
        url = self._bucket_url(bucket, "/iam/testPermissions", permissions=permissions)
        granted = self._json(self._request("GET", url)).get("permissions") or []
        return {p for p in granted if isinstance(p, str)}

    def anonymous_can(self, bucket: str, name: str | None = None) -> bool:
        """Whether a request WITHOUT credentials can read the object (or, with
        no name, list the bucket). Unreachable is an error, not a no."""
        try:
            if name is None:
                next(iter(self.list_objects(bucket, max_results=1, anonymous=True,
                                            first_page_only=True)), None)  # fmt: skip
            else:
                self.get_object(bucket, name, anonymous=True)
        except GCSError as error:
            if error.status in (401, 403, 404):
                return False
            raise
        return True
