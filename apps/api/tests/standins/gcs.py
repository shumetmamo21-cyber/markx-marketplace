"""A stand-in for Google Cloud Storage and the Compute Engine metadata server (D-111).

MarkX talks to Google Cloud Storage as the server's own service account,
with a token from the metadata server (`markx/core/gcs.py`). The open-source
emulators do not keep a bucket's retention policy, allow every delete and
have no permission check, so they cannot test what matters most here: a
backup bucket whose retention refuses deletes and overwrites, an account that
can only add and read, a bucket that must not be public. This stand-in keeps
exactly those rules, following Google's JSON API documentation, and nothing
it does not need:

- the metadata server's token (`/computeMetadata/v1/instance/service-
  accounts/default/token`, answered only with `Metadata-Flavor: Google`);
- per bucket: the permissions of each account (`storage.objects.create`,
  `.get`, `.list`, `.delete`, `storage.buckets.get`, `.update`, ...), a
  retention policy (period, locked or not), public reading, versioning;
- objects: metadata, `?alt=media` with `x-goog-hash`, listing in pages,
  deleting (refused while retained: `retentionPolicyNotMet`), multipart and
  resumable uploads (`ifGenerationMatch`, the MD5 checked, an overwrite
  needs the delete right and a retention that has passed);
- `iam/testPermissions`; Google's error format; a clock the tests move.

In the tests: `GCSStandIn().start()` on a free port (tests/storage/conftest.py).
In the rehearsal, inside a container of the API image (standard library only):

    python gcs.py --listen 0.0.0.0:8080 --public-url http://gcs:8080 \\
      --bucket markx-files:read-write --bucket markx-pictures:read-write:public \\
      --bucket markx-backups:add-read:retention=44d

NEVER for a real server: it has no security of its own.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import secrets
import threading
import zlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlsplit

READ = {"storage.objects.get", "storage.objects.list"}
ADD = {"storage.objects.create"}
WRITE = {"storage.objects.create", "storage.objects.delete", "storage.objects.update"}
READ_WRITE = READ | WRITE
ADMIN = READ_WRITE | {"storage.buckets.get", "storage.buckets.update",
                      "storage.buckets.setIamPolicy", "storage.buckets.getIamPolicy"}  # fmt: skip
SERVER = "server"  # the account the metadata server hands out by default


@dataclass
class Generation:
    data: bytes
    generation: int
    created: datetime
    content_type: str
    cache_control: str | None
    metadata: dict[str, str]
    deleted: datetime | None = None

    @property
    def md5(self) -> str:
        return base64.b64encode(hashlib.md5(self.data, usedforsecurity=False).digest()).decode()

    @property
    def crc32c(self) -> str:
        # Not Castagnoli: the stand-in's own checksum, only ever compared with itself.
        return base64.b64encode((zlib.crc32(self.data) & 0xFFFFFFFF).to_bytes(4, "big")).decode()


@dataclass
class Bucket:
    name: str
    permissions: dict[str, set[str]] = field(default_factory=dict)
    retention_seconds: int | None = None
    retention_locked: bool = False
    public: bool = False
    versioning: bool = False
    objects: dict[str, list[Generation]] = field(default_factory=dict)

    def live(self, name: str) -> Generation | None:
        found = [g for g in self.objects.get(name, []) if g.deleted is None]
        return found[-1] if found else None


@dataclass
class Upload:
    bucket: str
    name: str
    content_type: str
    cache_control: str | None
    metadata: dict[str, str]
    size: int | None
    if_generation_match: int | None
    identity: str
    received: bytearray = field(default_factory=bytearray)


class GCSError(Exception):
    def __init__(self, code: int, reason: str, message: str = "") -> None:
        super().__init__(message or reason)
        self.code, self.reason, self.message = code, reason, message or reason


class GCSStandIn:
    """The stand-in's state and its server. Every request is served under one
    lock: correct, not fast."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.buckets: dict[str, Bucket] = {}
        self.tokens: dict[str, str] = {}
        self.metadata_identity = SERVER
        self.token_lifetime = 3599
        self.clock_offset = timedelta(0)
        self.uploads: dict[str, Upload] = {}
        self.requests: list[tuple[str, str, bool]] = []  # method, path, authorized
        self.fail_next: list[int] = []  # statuses to answer with, once each
        self.fail_next_piece: list[int] = []  # the same, for pieces of a resumable upload
        self.corrupt_downloads = False
        self.metadata_header_required = True
        self.unknown_tokens = 0  # requests whose token the metadata server never issued
        self.external_ip = "127.0.0.1"
        self.project_number = "123456789012"
        self._generation = 1_700_000_000_000_000
        self._server: ThreadingHTTPServer | None = None
        self.base_url = ""

    # -- set-up ------------------------------------------------------------------------

    def now(self) -> datetime:
        return datetime.now(UTC) + self.clock_offset

    def add_bucket(self, name: str, *, permissions: set[str] | None = None,
                   identity: str = SERVER, retention_days: float | None = None,
                   locked: bool = False, public: bool = False,
                   versioning: bool = False) -> Bucket:  # fmt: skip
        with self.lock:
            bucket = Bucket(name, {identity: set(READ_WRITE if permissions is None else permissions)},
                            int(retention_days * 86400) if retention_days is not None else None,
                            locked, public, versioning)  # fmt: skip
            self.buckets[name] = bucket
            return bucket

    def token_for(self, identity: str) -> str:
        with self.lock:
            token = f"standin-token-{identity}-{secrets.token_hex(8)}"
            self.tokens[token] = identity
            return token

    def put_object(self, bucket: str, name: str, data: bytes, *,
                   content_type: str = "application/octet-stream") -> Generation:  # fmt: skip
        """Place an object directly, as someone else would have."""
        with self.lock:
            return self._store(self.buckets[bucket], name, data, content_type, None, {})

    def start(self, host: str = "127.0.0.1", port: int = 0, public_url: str | None = None) -> str:
        standin = self

        class Handler(_Handler):
            state = standin

        self._server = ThreadingHTTPServer((host, port), Handler)
        self._server.daemon_threads = True
        bound = self._server.server_address[1]
        self.base_url = public_url or f"http://{host}:{bound}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self.base_url

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()

    # -- the rules ---------------------------------------------------------------------

    def _next_generation(self) -> int:
        self._generation += 1
        return self._generation

    def _store(self, bucket: Bucket, name: str, data: bytes, content_type: str,
               cache_control: str | None, metadata: dict[str, str]) -> Generation:  # fmt: skip
        current = bucket.live(name)
        if current is not None:
            if bucket.versioning:
                current.deleted = self.now()
            else:
                bucket.objects[name].remove(current)
        made = Generation(data, self._next_generation(), self.now(), content_type,
                          cache_control, metadata)  # fmt: skip
        bucket.objects.setdefault(name, []).append(made)
        return made

    def _retained_until(self, bucket: Bucket, generation: Generation) -> datetime | None:
        if bucket.retention_seconds is None:
            return None
        return generation.created + timedelta(seconds=bucket.retention_seconds)

    def _require(self, bucket: Bucket, identity: str | None, permission: str) -> None:
        if identity is None:
            if bucket.public and permission in READ:
                return
            raise GCSError(401, "required", f"Anonymous caller does not have {permission} access.")
        if permission not in bucket.permissions.get(identity, set()):
            raise GCSError(403, "forbidden", f"{identity} does not have {permission} access.")

    def _check_overwrite(self, bucket: Bucket, name: str, identity: str,
                         if_generation_match: int | None) -> None:  # fmt: skip
        current = bucket.live(name)
        if if_generation_match is not None:
            expected = current.generation if current is not None else 0
            if if_generation_match != expected:
                raise GCSError(412, "conditionNotMet", "At least one of the pre-conditions you "
                               "specified did not hold.")  # fmt: skip
        if current is None:
            return
        # Replacing an object deletes the old one: it needs the delete right,
        # and a retention policy forbids it until the period has passed.
        self._require(bucket, identity, "storage.objects.delete")
        until = self._retained_until(bucket, current)
        if until is not None and until > self.now() and not bucket.versioning:
            raise GCSError(403, "retentionPolicyNotMet", "Object is under retention.")

    def resource(self, bucket: Bucket, name: str, generation: Generation) -> dict[str, Any]:
        body: dict[str, Any] = {
            "kind": "storage#object",
            "id": f"{bucket.name}/{name}/{generation.generation}",
            "name": name,
            "bucket": bucket.name,
            "generation": str(generation.generation),
            "metageneration": "1",
            "contentType": generation.content_type,
            "size": str(len(generation.data)),
            "md5Hash": generation.md5,
            "crc32c": generation.crc32c,
            "etag": base64.b64encode(str(generation.generation).encode()).decode(),
            "timeCreated": _rfc3339(generation.created),
            "updated": _rfc3339(generation.created),
            "storageClass": "STANDARD",
        }
        if generation.cache_control is not None:
            body["cacheControl"] = generation.cache_control
        if generation.metadata:
            body["metadata"] = dict(generation.metadata)
        until = self._retained_until(bucket, generation)
        if until is not None:
            body["retentionExpirationTime"] = _rfc3339(until)
        if generation.deleted is not None:
            body["timeDeleted"] = _rfc3339(generation.deleted)
        return body


def _rfc3339(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _multipart_parts(body: bytes, content_type: str) -> list[tuple[dict[str, str], bytes]]:
    match = re.search(r"boundary=\"?([^\";]+)\"?", content_type)
    if not match:
        raise GCSError(400, "invalid", "multipart upload without a boundary")
    boundary = b"--" + match.group(1).encode()
    parts: list[tuple[dict[str, str], bytes]] = []
    for chunk in body.split(boundary)[1:]:
        if chunk.startswith(b"--"):
            break
        chunk = chunk.removeprefix(b"\r\n")
        head, _, content = chunk.partition(b"\r\n\r\n")
        headers = {}
        for line in head.decode("latin-1").split("\r\n"):
            if ":" in line:
                key, value = line.split(":", 1)
                headers[key.strip().lower()] = value.strip()
        parts.append((headers, content.removesuffix(b"\r\n")))
    if len(parts) != 2:
        raise GCSError(400, "invalid", "a multipart upload has exactly two parts")
    return parts


class _Handler(BaseHTTPRequestHandler):
    state: GCSStandIn
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args: Any) -> None:
        pass

    # -- plumbing ----------------------------------------------------------------------

    def _send(self, status: int, body: bytes = b"", content_type: str = "application/json",
              headers: dict[str, str] | None = None) -> None:  # fmt: skip
        self.send_response(status)
        if body or status not in (204, 308):
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, payload: dict[str, Any],
              headers: dict[str, str] | None = None) -> None:  # fmt: skip
        self._send(status, json.dumps(payload).encode(), headers=headers)

    def _fail(self, error: GCSError) -> None:
        self._json(error.code, {"error": {"code": error.code, "message": error.message,
                                          "errors": [{"message": error.message, "domain": "global",
                                                      "reason": error.reason}]}})  # fmt: skip

    def _body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def _identity(self) -> str | None:
        header = self.headers.get("Authorization") or ""
        if not header:
            return None
        token = header.removeprefix("Bearer ").strip()
        identity = self.state.tokens.get(token)
        if identity is None:
            self.state.unknown_tokens += 1
            raise GCSError(401, "authError", "Invalid Credentials")
        return identity

    def _bucket(self, name: str) -> Bucket:
        bucket = self.state.buckets.get(name)
        if bucket is None:
            raise GCSError(404, "notFound", "The specified bucket does not exist.")
        return bucket

    def _route(self) -> None:
        state = self.state
        parts = urlsplit(self.path)
        query = {k: v[-1] for k, v in parse_qs(parts.query, keep_blank_values=True).items()}
        multi = parse_qs(parts.query)
        path = parts.path
        body = self._body() if self.command in ("POST", "PUT") else b""
        with state.lock:
            state.requests.append((self.command, path, bool(self.headers.get("Authorization"))))
            if path.startswith("/computeMetadata/"):
                return self._metadata(path)
            if state.fail_next:
                status = state.fail_next.pop(0)
                return self._fail(
                    GCSError(status, "backendError" if status >= 500 else "rateLimitExceeded")
                )
            try:
                identity = self._identity()
                self._serve(path, query, multi, identity, body)
            except GCSError as error:
                self._fail(error)

    do_GET = do_POST = do_PUT = do_DELETE = _route

    # -- the metadata server -----------------------------------------------------------

    def _metadata(self, path: str) -> None:
        state = self.state
        if state.metadata_header_required and self.headers.get("Metadata-Flavor") != "Google":
            return self._send(403, b"Missing Metadata-Flavor:Google header.", "text/html")
        simple = {
            # What the launch script asks the metadata server (D-111).
            "/computeMetadata/v1/instance/service-accounts/default/scopes":
                "https://www.googleapis.com/auth/cloud-platform\n",
            "/computeMetadata/v1/instance/network-interfaces/0/access-configs/0/external-ip":
                state.external_ip,
            "/computeMetadata/v1/project/numeric-project-id": state.project_number,
        }  # fmt: skip
        if path in simple:
            return self._send(200, simple[path].encode(), "application/text",
                              headers={"Metadata-Flavor": "Google"})  # fmt: skip
        if path != "/computeMetadata/v1/instance/service-accounts/default/token":
            return self._send(404, b"not found", "text/html")
        token = state.token_for(state.metadata_identity)
        self._json(200, {"access_token": token, "expires_in": state.token_lifetime,
                         "token_type": "Bearer"}, headers={"Metadata-Flavor": "Google"})  # fmt: skip

    # -- storage -----------------------------------------------------------------------

    def _serve(self, path: str, query: dict[str, str], multi: dict[str, list[str]],
               identity: str | None, body: bytes) -> None:  # fmt: skip
        state = self.state
        if path.startswith("/upload/storage/v1/b/") and self.command == "POST":
            bucket = self._bucket(unquote(path.split("/")[5]))
            if query.get("uploadType") == "multipart":
                return self._multipart(bucket, query, identity, body)
            if query.get("uploadType") == "resumable":
                return self._resumable_start(bucket, query, identity, body)
            raise GCSError(400, "invalid", "unknown uploadType")
        if path.startswith("/upload/storage/v1/b/") and self.command == "PUT":
            return self._resumable_put(query.get("upload_id", ""), body)
        match = re.fullmatch(r"/storage/v1/b/([^/]+)(/.*)?", path)
        if not match:
            raise GCSError(404, "notFound", "no such endpoint")
        bucket = self._bucket(unquote(match.group(1)))
        tail = match.group(2) or ""
        if tail == "" and self.command == "GET":
            state._require(bucket, identity, "storage.buckets.get")
            resource: dict[str, Any] = {"kind": "storage#bucket", "name": bucket.name,
                                        "versioning": {"enabled": bucket.versioning}}  # fmt: skip
            if bucket.retention_seconds is not None:
                resource["retentionPolicy"] = {"retentionPeriod": str(bucket.retention_seconds),
                                               "effectiveTime": _rfc3339(state.now()),
                                               "isLocked": bucket.retention_locked}  # fmt: skip
            return self._json(200, resource)
        if tail == "/iam/testPermissions" and self.command == "GET":
            if identity is None:
                raise GCSError(401, "required", "Anonymous caller")
            asked = multi.get("permissions", [])
            held = bucket.permissions.get(identity, set())
            return self._json(200, {"kind": "storage#testIamPermissionsResponse",
                                    "permissions": [p for p in asked if p in held]})  # fmt: skip
        if tail == "/o" and self.command == "GET":
            return self._list(bucket, query, identity)
        if tail.startswith("/o/"):
            name = unquote(tail[3:])
            if self.command == "GET":
                return self._get(bucket, name, query, identity)
            if self.command == "DELETE":
                return self._delete(bucket, name, query, identity)
        raise GCSError(404, "notFound", "no such endpoint")

    def _find(self, bucket: Bucket, name: str, query: dict[str, str]) -> Generation:
        if "generation" in query:
            for generation in bucket.objects.get(name, []):
                if str(generation.generation) == query["generation"]:
                    return generation
            raise GCSError(404, "notFound", "No such object.")
        found = bucket.live(name)
        if found is None:
            raise GCSError(404, "notFound", "No such object.")
        return found

    def _get(self, bucket: Bucket, name: str, query: dict[str, str], identity: str | None) -> None:
        self.state._require(bucket, identity, "storage.objects.get")
        generation = self._find(bucket, name, query)
        if query.get("alt") != "media":
            return self._json(200, self.state.resource(bucket, name, generation))
        data = generation.data
        if self.state.corrupt_downloads and data:
            data = bytes([data[0] ^ 0xFF]) + data[1:]
        self._send(200, data, generation.content_type, headers={
            "x-goog-hash": f"crc32c={generation.crc32c},md5={generation.md5}",
            "x-goog-generation": str(generation.generation),
        })  # fmt: skip

    def _delete(
        self, bucket: Bucket, name: str, query: dict[str, str], identity: str | None
    ) -> None:
        state = self.state
        state._require(bucket, identity, "storage.objects.delete")
        generation = self._find(bucket, name, query)
        until = state._retained_until(bucket, generation)
        if until is not None and until > state.now():
            raise GCSError(403, "retentionPolicyNotMet",
                           f"Object '{name}' is subject to bucket's retention policy and cannot "
                           f"be deleted, overwritten or archived until {_rfc3339(until)}")  # fmt: skip
        if bucket.versioning and generation.deleted is None and "generation" not in query:
            generation.deleted = state.now()
        else:
            bucket.objects[name].remove(generation)
            if not bucket.objects[name]:
                del bucket.objects[name]
        self._send(204)

    def _list(self, bucket: Bucket, query: dict[str, str], identity: str | None) -> None:
        state = self.state
        state._require(bucket, identity, "storage.objects.list")
        prefix = query.get("prefix", "")
        versions = query.get("versions") == "true"
        rows: list[tuple[str, Generation]] = []
        for name in sorted(bucket.objects):
            if not name.startswith(prefix):
                continue
            for generation in bucket.objects[name]:
                if versions or generation.deleted is None:
                    rows.append((name, generation))
        start = int(query.get("pageToken") or 0)
        size = max(1, min(int(query.get("maxResults") or 1000), 1000))
        page = rows[start : start + size]
        answer: dict[str, Any] = {"kind": "storage#objects",
                                  "items": [state.resource(bucket, n, g) for n, g in page]}  # fmt: skip
        if start + size < len(rows):
            answer["nextPageToken"] = str(start + size)
        self._json(200, answer)

    def _multipart(self, bucket: Bucket, query: dict[str, str], identity: str | None,
                   body: bytes) -> None:  # fmt: skip
        state = self.state
        if identity is None:
            raise GCSError(401, "required", "Anonymous caller")
        state._require(bucket, identity, "storage.objects.create")
        (_meta_headers, meta), (media_headers, media) = _multipart_parts(
            body, self.headers.get("Content-Type") or ""
        )
        resource = json.loads(meta)
        name = resource.get("name") or query.get("name")
        if not name:
            raise GCSError(400, "required", "Required object name")
        expected_md5 = resource.get("md5Hash")
        made_md5 = base64.b64encode(hashlib.md5(media, usedforsecurity=False).digest()).decode()
        if expected_md5 is not None and expected_md5 != made_md5:
            raise GCSError(400, "invalid", "Provided MD5 hash doesn't match calculated MD5 hash.")
        match = query.get("ifGenerationMatch")
        state._check_overwrite(bucket, name, identity, int(match) if match is not None else None)
        stored = state._store(bucket, name, media,
                              resource.get("contentType") or media_headers.get("content-type", ""),
                              resource.get("cacheControl"), resource.get("metadata") or {})  # fmt: skip
        self._json(200, state.resource(bucket, name, stored))

    def _resumable_start(self, bucket: Bucket, query: dict[str, str], identity: str | None,
                         body: bytes) -> None:  # fmt: skip
        state = self.state
        if identity is None:
            raise GCSError(401, "required", "Anonymous caller")
        state._require(bucket, identity, "storage.objects.create")
        resource = json.loads(body or b"{}")
        name = resource.get("name") or query.get("name")
        if not name:
            raise GCSError(400, "required", "Required object name")
        match = query.get("ifGenerationMatch")
        # Google checks the precondition when the upload finishes; so does this.
        size = self.headers.get("X-Upload-Content-Length")
        upload_id = secrets.token_urlsafe(24)
        state.uploads[upload_id] = Upload(
            bucket.name, name, resource.get("contentType") or self.headers.get(
                "X-Upload-Content-Type", "application/octet-stream"),
            resource.get("cacheControl"), resource.get("metadata") or {},
            int(size) if size is not None else None, int(match) if match is not None else None,
            identity,
        )  # fmt: skip
        location = (f"{state.base_url}/upload/storage/v1/b/{quote(bucket.name, safe='')}/o"
                    f"?uploadType=resumable&upload_id={upload_id}")  # fmt: skip
        self._send(200, b"", headers={"Location": location})

    def _resumable_put(self, upload_id: str, body: bytes) -> None:
        state = self.state
        upload = state.uploads.get(upload_id)
        if upload is None:
            raise GCSError(404, "notFound", "No such upload session.")
        if body and state.fail_next_piece:
            # The piece is lost on the way: nothing of it is kept.
            status = state.fail_next_piece.pop(0)
            raise GCSError(status, "backendError")
        content_range = self.headers.get("Content-Range") or ""
        status = re.fullmatch(r"bytes \*/(\d+|\*)", content_range)
        piece = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+|\*)", content_range)
        if status:
            total = status.group(1)
            if total != "*" and int(total) == len(upload.received):
                return self._finish(upload_id, upload)
            headers = {"Range": f"bytes=0-{len(upload.received) - 1}"} if upload.received else {}
            return self._send(308, headers=headers)
        if not piece:
            raise GCSError(400, "invalid", "Content-Range is required")
        first, last, total = int(piece.group(1)), int(piece.group(2)), piece.group(3)
        if first != len(upload.received) or last - first + 1 != len(body):
            raise GCSError(400, "invalid", "The piece does not continue the upload")
        if total != "*" and upload.size is not None and int(total) != upload.size:
            raise GCSError(400, "invalid", "The total does not match the upload's size")
        upload.received.extend(body)
        if total != "*" and len(upload.received) == int(total):
            return self._finish(upload_id, upload)
        if len(body) % (256 * 1024):
            raise GCSError(
                400, "invalid", "A piece that is not the last must be a multiple of 256 KiB"
            )
        self._send(308, headers={"Range": f"bytes=0-{len(upload.received) - 1}"})

    def _finish(self, upload_id: str, upload: Upload) -> None:
        state = self.state
        bucket = self._bucket(upload.bucket)
        del state.uploads[upload_id]
        state._check_overwrite(bucket, upload.name, upload.identity, upload.if_generation_match)
        stored = state._store(bucket, upload.name, bytes(upload.received), upload.content_type,
                              upload.cache_control, upload.metadata)  # fmt: skip
        self._json(200, state.resource(bucket, upload.name, stored))


# -- the command line, for the rehearsal ---------------------------------------------------

_PERMISSION_SETS = {"read-write": READ_WRITE, "add-read": ADD | READ, "read": READ, "admin": ADMIN}


def _bucket_spec(standin: GCSStandIn, spec: str) -> None:
    """NAME:RIGHTS[:public][:retention=44d][:locked]; RIGHTS one of read-write,
    add-read, read, admin (for the server's account)."""
    name, rights, *flags = spec.split(":")
    retention: float | None = None
    for flag in flags:
        if flag.startswith("retention="):
            retention = float(flag.removeprefix("retention=").removesuffix("d"))
    standin.add_bucket(name, permissions=_PERMISSION_SETS[rights], retention_days=retention,
                       locked="locked" in flags, public="public" in flags)  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="A stand-in for Google Cloud Storage (tests only)")
    parser.add_argument("--listen", default="127.0.0.1:8080")
    parser.add_argument("--public-url", default=None, help="how other containers reach it")
    parser.add_argument("--bucket", action="append", default=[], help=_bucket_spec.__doc__)
    parser.add_argument("--external-ip", default="127.0.0.1")
    parser.add_argument("--project-number", default="123456789012")
    arguments = parser.parse_args(argv)
    standin = GCSStandIn()
    standin.external_ip = arguments.external_ip
    standin.project_number = arguments.project_number
    for spec in arguments.bucket:
        _bucket_spec(standin, spec)
    host, _, port = arguments.listen.rpartition(":")
    url = standin.start(host, int(port), arguments.public_url)
    print(f"gcs stand-in listening on {url}", flush=True)  # noqa: T201
    threading.Event().wait()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
