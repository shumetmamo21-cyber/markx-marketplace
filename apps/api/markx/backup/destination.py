"""Where backup sets are kept (D-094): one interface, two adapters.

- `S3Destination`: a dedicated bucket on any S3-compatible service (Amazon
  S3, Cloudflare R2; MinIO for tests), with its own credentials, never the
  machine's. Everything lives under one prefix. No object is ever made
  public and no link to one is ever made.
- `GCSDestination` (D-111): a dedicated Google Cloud Storage bucket, reached
  as the Google Cloud server's own service account, never with a key; its
  RETENTION POLICY stands in for S3's object lock (below).
- `LocalDestination`: a folder, for a laptop and the tests. It is never
  off-server, and staging and production refuse it (`config.py`).

Every upload is verified before it counts: the size from the destination
must match, and the object is read back in full and its SHA-256 compared
with the bytes that were sent. An S3 upload is atomic (the object appears
only once complete); a multipart upload that fails is aborted, and parts
left by a killed process are aborted by `abort_stale_uploads`. A folder
upload is written beside its target and renamed into place.

Failures are either `DestinationUnavailable` (worth retrying later: a
timeout, an unreachable endpoint, throttling, a provider error) or
`DestinationError` (a setting is wrong: refused credentials, a missing or
public bucket). Neither ever carries a credential.

**The server never deletes a backup (BK-1).** The backup service only adds,
reads and lists; its key is given no delete right at all. Deleting old sets
is retention's job (`retention.py`), run away from the server with its own
key, through `purge`, which removes every version of an object and leaves an
object that is still under an object lock in place.

**Object lock (BK-1).** When a lock is required (always on staging and
production), `check_access` refuses a bucket without S3 Object Lock in
COMPLIANCE mode whose default retention is at least the required number of
days, so every object the server writes is undeletable, by anyone, for that
long. `extend_lock` lengthens one object's lock (COMPLIANCE never allows
shortening), for a blob an old set uploaded that a new set reuses.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import IO, TYPE_CHECKING, Protocol, cast

from boto3.exceptions import S3UploadFailedError
from boto3.s3.transfer import TransferConfig
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectTimeoutError,
    EndpointConnectionError,
    ReadTimeoutError,
)
from urllib3.exceptions import HTTPError as Urllib3Error

from markx.core.gcs import (
    UPLOAD_CHUNK_BYTES,
    GCSClient,
    GCSError,
    GCSNotFound,
    parse_time,
)
from markx.core.storage import ObjectStorageSettings, make_s3_client

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)*$")
_COPY_BUFFER = 1024 * 1024
SHA256_METADATA = "markx-sha256"


class DestinationError(Exception):
    """A setting is wrong or the destination is unsafe; retrying will not help."""

    retryable = False

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class DestinationUnavailable(DestinationError):
    """The destination did not answer properly now; a later attempt may work."""

    retryable = True


class VerificationFailed(DestinationError):
    """What the destination holds is not what was sent (BK-3). The object is
    then treated as never uploaded: the server cannot delete it, so it is
    never reused, and the next run uploads it again over it."""

    retryable = True

    def __init__(self, reason: str, key: str | None = None) -> None:
        super().__init__(reason)
        self.key = key


class ObjectMissing(DestinationError):
    """The object is not at the destination."""


@dataclass(frozen=True, slots=True)
class RemoteObject:
    key: str
    size: int
    last_modified: datetime
    # The destination's own fingerprint of the stored bytes (the ETag; for a
    # folder, the file's size, change time and inode). It changes whenever
    # the object is written again, whoever writes it (BK-3).
    etag: str | None = None
    # Until when the object is under an object lock, when the destination says.
    locked_until: datetime | None = None


@dataclass(frozen=True, slots=True)
class LockRule:
    """A bucket's object lock, as the provider reports it."""

    mode: str
    days: int


@dataclass(frozen=True, slots=True)
class ObjectVersion:
    key: str
    version_id: str | None
    last_modified: datetime
    is_latest: bool
    delete_marker: bool
    # A delete marker has neither.
    size: int | None = None
    etag: str | None = None


def checked(key: str) -> str:
    if not _KEY.fullmatch(key) or len(key) > 512:
        raise DestinationError("unsafe_key")
    return key


class Destination(Protocol):
    identity: str
    offsite: bool
    # Whether one object's lock can be lengthened (S3's object lock can; a
    # Google bucket's retention policy cannot, D-111).
    extends_locks: bool

    # The lock the bucket was found to have by `check_access`, when one is required.
    lock: LockRule | None

    def check_access(self) -> None: ...

    def put_file(self, key: str, path: Path, sha256: str) -> RemoteObject: ...

    def head(self, key: str) -> RemoteObject | None: ...

    def reader(
        self, key: str, version_id: str | None = None
    ) -> AbstractContextManager[IO[bytes]]: ...

    def read_bytes(self, key: str, *, limit: int, version_id: str | None = None) -> bytes: ...

    def list(self, prefix: str) -> Iterator[RemoteObject]: ...

    def delete(self, key: str) -> None: ...

    def purge(self, key: str) -> bool: ...

    def list_versions(self, prefix: str) -> Iterator[ObjectVersion]: ...

    def versions(self, key: str) -> Sequence[ObjectVersion]: ...

    def extend_lock(self, key: str, until: datetime) -> datetime | None: ...

    def abort_stale_uploads(self, older_than: timedelta) -> int: ...

    def anonymous_can_read(self, key: str) -> bool: ...

    def stated_sha256(self, key: str) -> str | None: ...


def _hash_stream(stream: IO[bytes]) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    while chunk := stream.read(_COPY_BUFFER):
        digest.update(chunk)
        size += len(chunk)
    return digest.hexdigest(), size


# -- a folder: a laptop and the tests -------------------------------------------------


def _local_etag(info: os.stat_result) -> str:
    return f"{info.st_size}-{info.st_mtime_ns}-{info.st_ino}"


class LocalDestination:
    offsite = False
    lock: LockRule | None = None  # a folder has no object lock
    extends_locks = True  # nothing to lengthen

    def __init__(self, root: Path, *, prefix: str) -> None:
        self._root = root.resolve()
        self._prefix = prefix
        self.identity = f"local:{self._root}/{prefix}"

    def _path(self, key: str) -> Path:
        path = self._root / self._prefix / checked(key)
        # Nothing on the way may be a link out of the folder.
        resolved = path.resolve()
        if self._root not in resolved.parents and resolved != self._root:
            raise DestinationError("unsafe_key")
        for parent in [path, *path.parents]:
            if parent == self._root:
                break
            if parent.is_symlink():
                raise DestinationError("symlink_in_destination")
        return path

    def check_access(self) -> None:
        try:
            (self._root / self._prefix).mkdir(parents=True, exist_ok=True, mode=0o700)
        except OSError as exc:
            raise DestinationUnavailable(f"folder_unwritable:{type(exc).__name__}") from None

    def put_file(self, key: str, path: Path, sha256: str) -> RemoteObject:
        target = self._path(key)
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        partial = target.with_name(target.name + ".partial")
        try:
            with path.open("rb") as source, open(partial, "wb") as out:
                shutil.copyfileobj(source, out, _COPY_BUFFER)
                out.flush()
                os.fsync(out.fileno())
            partial.chmod(0o600)
            os.replace(partial, target)
        except OSError as exc:
            partial.unlink(missing_ok=True)
            raise DestinationUnavailable(f"write_failed:{type(exc).__name__}") from None
        return self._verify(key, path.stat().st_size, sha256)

    def _verify(self, key: str, size: int, sha256: str) -> RemoteObject:
        before = self.head(key)
        with self.reader(key) as stream:
            got_sha, got_size = _hash_stream(stream)
        if before is None or got_size != size or got_sha != sha256:
            raise VerificationFailed("readback_mismatch", key)
        return before

    def head(self, key: str) -> RemoteObject | None:
        path = self._path(key)
        try:
            info = path.stat()
        except FileNotFoundError:
            return None
        return RemoteObject(key, info.st_size, datetime.fromtimestamp(info.st_mtime, UTC),
                            _local_etag(info))  # fmt: skip

    @contextmanager
    def reader(self, key: str, version_id: str | None = None) -> Iterator[IO[bytes]]:
        if version_id is not None:
            raise ObjectMissing("missing")  # a folder keeps one version of each file
        try:
            handle = self._path(key).open("rb")
        except FileNotFoundError:
            raise ObjectMissing("missing") from None
        with handle:
            yield handle

    def read_bytes(self, key: str, *, limit: int, version_id: str | None = None) -> bytes:
        with self.reader(key, version_id) as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise DestinationError("object_too_large")
        return data

    def list(self, prefix: str) -> Iterator[RemoteObject]:
        base = self._root / self._prefix
        start = base / prefix if prefix else base
        if not start.exists():
            return
        for path in sorted(start.rglob("*")):
            if path.is_symlink() or not path.is_file() or path.name.endswith(".partial"):
                continue
            key = path.relative_to(base).as_posix()
            info = path.stat()
            yield RemoteObject(key, info.st_size, datetime.fromtimestamp(info.st_mtime, UTC),
                               _local_etag(info))  # fmt: skip

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def purge(self, key: str) -> bool:
        self.delete(key)
        return True

    def list_versions(self, prefix: str) -> Iterator[ObjectVersion]:
        for obj in self.list(prefix):
            yield ObjectVersion(obj.key, None, obj.last_modified, True, False, obj.size, obj.etag)

    def versions(self, key: str) -> Sequence[ObjectVersion]:
        """A folder keeps only the current file: there is never an older copy."""
        obj = self.head(key)
        if obj is None:
            return []
        return [ObjectVersion(key, None, obj.last_modified, True, False, obj.size, obj.etag)]

    def extend_lock(self, key: str, until: datetime) -> datetime | None:
        return None

    def anonymous_can_read(self, key: str) -> bool:
        """A folder is read by who may read this machine's files, by nobody else."""
        return False

    def stated_sha256(self, key: str) -> str | None:
        return None  # nothing is written beside a file

    def abort_stale_uploads(self, older_than: timedelta) -> int:
        cutoff = datetime.now(UTC) - older_than
        removed = 0
        base = self._root / self._prefix
        if not base.exists():
            return 0
        for path in base.rglob("*.partial"):
            if not path.is_symlink() and datetime.fromtimestamp(path.stat().st_mtime, UTC) < cutoff:
                path.unlink(missing_ok=True)
                removed += 1
        return removed


# -- an S3-compatible bucket -------------------------------------------------------------

_UNAVAILABLE_CODES = frozenset(
    {"SlowDown", "RequestTimeout", "InternalError", "ServiceUnavailable", "503", "500",
     "Throttling", "ThrottlingException", "RequestTimeTooSkewed"}
)  # fmt: skip


def _translate(exc: Exception) -> DestinationError:
    """A provider failure as one of ours, with the provider's code only."""
    if isinstance(exc, ClientError):
        code = str(exc.response.get("Error", {}).get("Code", "unknown"))
        if code in ("NoSuchKey", "404", "NotFound"):
            return ObjectMissing("missing")
        if code in _UNAVAILABLE_CODES:
            return DestinationUnavailable(f"provider:{code}")
        return DestinationError(f"provider:{code}")
    if isinstance(exc, ConnectTimeoutError | ReadTimeoutError):
        return DestinationUnavailable("timeout")
    if isinstance(exc, EndpointConnectionError):
        return DestinationUnavailable("unreachable")
    if isinstance(exc, S3UploadFailedError):
        return DestinationUnavailable("upload_failed")
    if isinstance(exc, BotoCoreError):
        return DestinationUnavailable(type(exc).__name__)
    raise exc


@contextmanager
def _provider() -> Iterator[None]:
    try:
        yield
    except (ClientError, BotoCoreError, S3UploadFailedError) as exc:
        raise _translate(exc) from None


# A version that cannot be removed because an object lock still holds it.
# AWS answers AccessDenied, MinIO InvalidRequest (verified with MinIO only).
_LOCKED_CODES = frozenset({"AccessDenied", "InvalidRequest", "ObjectLocked"})


class S3Destination:
    offsite: bool
    extends_locks = True  # COMPLIANCE allows lengthening, never shortening

    def __init__(
        self,
        settings: ObjectStorageSettings,
        *,
        prefix: str,
        offsite: bool,
        identity: str,
        client: S3Client | None = None,
        multipart_threshold: int = 64 * 1024 * 1024,
        lock_min_days: int | None = None,
    ) -> None:
        self._settings = settings
        self._bucket = settings.private_bucket
        self._prefix = prefix
        self._client = client or make_s3_client(settings)
        self.offsite = offsite
        self.identity = identity
        # When set, the bucket must have an object lock this long (BK-1).
        self._lock_min_days = lock_min_days
        self.lock: LockRule | None = None
        self._transfer = TransferConfig(
            multipart_threshold=multipart_threshold,
            multipart_chunksize=max(multipart_threshold, 5 * 1024 * 1024),
            use_threads=False,
        )

    def _full(self, key: str) -> str:
        return f"{self._prefix}/{checked(key)}"

    def check_access(self) -> None:
        """The bucket answers with our keys, and NOT without them."""
        with _provider():
            try:
                self._client.head_bucket(Bucket=self._bucket)
            except ClientError as exc:
                code = str(exc.response.get("Error", {}).get("Code", ""))
                if code in ("404", "NoSuchBucket", "NotFound"):
                    raise DestinationError("provider:NoSuchBucket") from None
                raise
        if self._anonymous_can_list():
            raise DestinationError("bucket_is_public")
        if self._lock_min_days is not None:
            self.lock = self._checked_lock(self._lock_min_days)

    def lock_rule(self) -> LockRule | None:
        """The bucket's default object lock, or None when it has none."""
        try:
            with _provider():
                config = self._client.get_object_lock_configuration(Bucket=self._bucket)
        except DestinationError as exc:
            if exc.reason in (
                "provider:ObjectLockConfigurationNotFoundError",
                "provider:ObjectLockConfigurationNotFound",
            ):
                return None
            raise
        lock = config.get("ObjectLockConfiguration", {})
        if lock.get("ObjectLockEnabled") != "Enabled":
            return None
        default = lock.get("Rule", {}).get("DefaultRetention", {})
        days = int(default.get("Days") or 0) + 365 * int(default.get("Years") or 0)
        if not default.get("Mode") or days <= 0:
            return None
        return LockRule(str(default["Mode"]), days)

    def _checked_lock(self, min_days: int) -> LockRule:
        """Refuse a bucket whose objects anyone could delete (BK-1). COMPLIANCE
        only: a GOVERNANCE lock can be lifted by a key with the bypass right.
        PROVISIONAL (D-096): requiring a lock, its mode and its minimum period
        are for the founder to confirm with F-16. Whether Cloudflare R2's own
        "bucket locks" answer this S3 call, and how, is NOT VERIFIED: if they
        do not, an R2 bucket is refused here. Test it once F-16 is decided."""
        rule = self.lock_rule()
        if rule is None:
            raise DestinationError("object_lock_missing")
        if rule.mode != "COMPLIANCE":
            raise DestinationError(f"object_lock_not_compliance:{rule.mode}")
        if rule.days < min_days:
            raise DestinationError(f"object_lock_too_short:{rule.days}<{min_days}")
        return rule

    def _anonymous_can_list(self) -> bool:
        anonymous = make_s3_client(self._settings, unsigned=True)
        try:
            anonymous.list_objects_v2(Bucket=self._bucket, Prefix=self._prefix + "/", MaxKeys=1)
        except (ClientError, BotoCoreError):
            return False
        finally:
            anonymous.close()
        return True

    def anonymous_can_read(self, key: str) -> bool:
        """Whether a request without credentials can read the object. Raises when
        the answer is neither (BK-13): unreachable is a doubt, not a "no"."""
        anonymous = make_s3_client(self._settings, unsigned=True)
        try:
            anonymous.head_object(Bucket=self._bucket, Key=self._full(key))
        except ClientError as exc:
            status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            # Refused, in whatever words: R2 is said to answer 400. "Too many" and "too
            # slow" are no answer.
            if isinstance(status, int) and 400 <= status < 500 and status not in (408, 429):
                return False
            raise _translate(exc) from None
        except BotoCoreError as exc:
            raise _translate(exc) from None
        finally:
            anonymous.close()
        return True

    def stated_sha256(self, key: str) -> str | None:
        """The SHA-256 written beside the object when it was put there."""
        with _provider():
            response = self._client.head_object(Bucket=self._bucket, Key=self._full(key))
        return response.get("Metadata", {}).get(SHA256_METADATA)

    def put_file(self, key: str, path: Path, sha256: str) -> RemoteObject:
        extra: dict[str, object] = {
            "ContentType": "application/octet-stream",
            "CacheControl": "no-store",
            "Metadata": {SHA256_METADATA: sha256},
        }
        if self._settings.encryption is not None:
            extra["ServerSideEncryption"] = self._settings.encryption
        with _provider():
            # Multipart uploads that fail are aborted by the transfer manager.
            self._client.upload_file(
                str(path), self._bucket, self._full(key), ExtraArgs=extra, Config=self._transfer
            )
        size = path.stat().st_size
        remote = self.head(key)
        if remote is None or remote.size != size:
            raise VerificationFailed("size_mismatch", key)
        with self.reader(key) as stream:
            got_sha, got_size = _hash_stream(stream)
        if got_size != size or got_sha != sha256:
            raise VerificationFailed("readback_mismatch", key)
        if self.lock is not None and remote.locked_until is None:
            # The bucket's default lock did not reach this object.
            raise VerificationFailed("object_not_locked", key)
        return remote

    def head(self, key: str) -> RemoteObject | None:
        try:
            with _provider():
                response = self._client.head_object(Bucket=self._bucket, Key=self._full(key))
        except ObjectMissing:
            return None
        return RemoteObject(key, int(response["ContentLength"]), response["LastModified"],
                            response.get("ETag"), response.get("ObjectLockRetainUntilDate"))  # fmt: skip

    @contextmanager
    def reader(self, key: str, version_id: str | None = None) -> Iterator[IO[bytes]]:
        """The object's current bytes, or one older version's (RN-1): a
        version kept by the bucket's versioning and object lock after the
        object was written again."""
        args: dict[str, str] = {"Bucket": self._bucket, "Key": self._full(key)}
        if version_id is not None:
            args["VersionId"] = version_id
        with _provider():
            response = self._client.get_object(**args)  # type: ignore[arg-type]
        body = response["Body"]
        try:
            with _provider():
                yield body  # type: ignore[misc]
        finally:
            body.close()

    def read_bytes(self, key: str, *, limit: int, version_id: str | None = None) -> bytes:
        with self.reader(key, version_id) as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise DestinationError("object_too_large")
        return data

    def list(self, prefix: str) -> Iterator[RemoteObject]:
        full_prefix = f"{self._prefix}/{prefix}"
        paginator = self._client.get_paginator("list_objects_v2")
        with _provider():
            for page in paginator.paginate(Bucket=self._bucket, Prefix=full_prefix):
                for item in page.get("Contents", []):
                    key = item["Key"][len(self._prefix) + 1 :]
                    yield RemoteObject(key, int(item["Size"]), item["LastModified"],
                                       item.get("ETag"))  # fmt: skip

    def delete(self, key: str) -> None:
        """A plain delete. On a versioned bucket it only hides the object
        behind a delete marker; retention uses `purge` instead."""
        with _provider():
            self._client.delete_object(Bucket=self._bucket, Key=self._full(key))

    def list_versions(self, prefix: str) -> Iterator[ObjectVersion]:
        """Every version and delete marker under `prefix` (an unversioned
        bucket reports one version per object, id "null")."""
        full_prefix = f"{self._prefix}/{prefix}"
        paginator = self._client.get_paginator("list_object_versions")
        with _provider():
            for page in paginator.paginate(Bucket=self._bucket, Prefix=full_prefix):
                for item, marker in [(v, False) for v in page.get("Versions", [])] + [
                    (m, True) for m in page.get("DeleteMarkers", [])
                ]:
                    size = cast("int | None", item.get("Size"))
                    yield ObjectVersion(item["Key"][len(self._prefix) + 1 :],
                                        item.get("VersionId"), item["LastModified"],
                                        bool(item.get("IsLatest")), marker,
                                        int(size) if size is not None else None,
                                        cast("str | None", item.get("ETag")))  # fmt: skip

    def versions(self, key: str) -> Sequence[ObjectVersion]:
        """Every stored version of exactly this object, newest first, without
        delete markers (RN-1). An unversioned bucket reports one, id "null"."""
        found = [v for v in self.list_versions(key) if v.key == key and not v.delete_marker]
        return sorted(found, key=lambda v: (v.is_latest, v.last_modified), reverse=True)

    def purge(self, key: str) -> bool:
        """Remove EVERY version of one object and its delete markers, so that
        retention really frees the space on a versioned bucket. False when an
        object lock still holds a version: that version stays, and a later
        run removes it once the lock has passed. Retention only."""
        full = self._full(key)
        held = False
        versions = [v for v in self.list_versions(key) if v.key == key]
        if not versions:
            return True
        for version in versions:
            try:
                if version.version_id:
                    self._client.delete_object(
                        Bucket=self._bucket, Key=full, VersionId=version.version_id
                    )
                else:
                    self._client.delete_object(Bucket=self._bucket, Key=full)
            except ClientError as exc:
                code = str(exc.response.get("Error", {}).get("Code", ""))
                if code in _LOCKED_CODES and self._version_locked(full, version.version_id):
                    held = True
                    continue
                raise _translate(exc) from None
            except BotoCoreError as exc:
                raise _translate(exc) from None
        return not held

    def _version_locked(self, full: str, version_id: str | None) -> bool:
        """Whether a refusal was the lock's, not a missing right of the key."""
        args: dict[str, str] = {"Bucket": self._bucket, "Key": full}
        if version_id:
            args["VersionId"] = version_id
        try:
            retention = self._client.get_object_retention(**args)  # type: ignore[arg-type]
        except (ClientError, BotoCoreError):
            return False
        until = retention.get("Retention", {}).get("RetainUntilDate")
        return until is not None and until > datetime.now(UTC)

    def extend_lock(self, key: str, until: datetime) -> datetime | None:
        """Lengthen this object's COMPLIANCE lock to `until` (never shortens:
        the provider refuses that). Returns the new date."""
        with _provider():
            self._client.put_object_retention(
                Bucket=self._bucket, Key=self._full(key),
                Retention={"Mode": "COMPLIANCE", "RetainUntilDate": until},
            )  # fmt: skip
        head = self.head(key)
        return head.locked_until if head else None

    def abort_stale_uploads(self, older_than: timedelta) -> int:
        cutoff = datetime.now(UTC) - older_than
        aborted = 0
        # Every page (BK-14): one answer names a thousand at most.
        paginator = self._client.get_paginator("list_multipart_uploads")
        with _provider():
            for page in paginator.paginate(Bucket=self._bucket, Prefix=self._prefix + "/"):
                for upload in page.get("Uploads", []):
                    if upload["Initiated"] < cutoff:
                        self._client.abort_multipart_upload(
                            Bucket=self._bucket, Key=upload["Key"], UploadId=upload["UploadId"]
                        )
                        aborted += 1
        return aborted

    def close(self) -> None:
        self._client.close()


# -- a Google Cloud Storage bucket, as the server's own service account (D-111) ---------

# Rights that would let this server destroy a backup in a bucket with a
# retention policy. Deleting is refused outright (D-096: the server is never
# given the right). Changing the bucket or who may use it would let it lift a
# retention policy that is not locked first; a locked one nobody can lift.
_DELETE_RIGHT = "storage.objects.delete"
_LIFT_RIGHTS = ("storage.buckets.update", "storage.buckets.setIamPolicy")
_NEEDED_RIGHTS = ("storage.objects.create", "storage.objects.get", "storage.objects.list")


def _from_google(exc: GCSError) -> DestinationError:
    if isinstance(exc, GCSNotFound):
        return ObjectMissing("missing")
    if exc.retryable:
        return DestinationUnavailable(f"provider:{exc.reason}")
    return DestinationError(f"provider:{exc.reason}")


@contextmanager
def _google() -> Iterator[None]:
    try:
        yield
    except GCSError as exc:
        raise _from_google(exc) from None
    except Urllib3Error as exc:
        # The connection broke while an object was being read.
        raise DestinationUnavailable(f"connection_lost:{type(exc).__name__}") from None


class GCSDestination:
    """A dedicated bucket in Google Cloud Storage, reached as the Google Cloud
    server's own service account (D-111): no key. Everything lives under one
    prefix. The server only adds, reads and lists, and every upload asks
    Google never to replace an object (`ifGenerationMatch=0`).

    **In place of S3's object lock**, the bucket's RETENTION POLICY (the
    founder's decision: Google has no S3 object lock). When a lock is required
    (always on staging and production), `check_access` refuses a bucket
    without a retention policy of at least the required days, a bucket that
    answers without credentials, and an account that could delete from it or
    lift an unlocked policy. Google keeps each object for the bucket's period
    from the moment it was written and cannot lengthen one object's
    retention: `extends_locks` is False, and the runner uploads a reused file
    again under a new name when its copy would be kept too briefly."""

    extends_locks = False

    def __init__(
        self,
        client: GCSClient,
        bucket: str,
        *,
        prefix: str,
        offsite: bool,
        identity: str,
        lock_min_days: int | None = None,
        chunk_bytes: int = UPLOAD_CHUNK_BYTES,
    ) -> None:
        self._client = client
        self._bucket = bucket
        self._prefix = prefix
        self._chunk = chunk_bytes
        self.offsite = offsite
        self.identity = identity
        self._lock_min_days = lock_min_days
        self.lock: LockRule | None = None

    def _full(self, key: str) -> str:
        return f"{self._prefix}/{checked(key)}"

    def _remote(self, key: str, found: dict[str, object]) -> RemoteObject:
        modified = parse_time(found.get("updated")) or parse_time(found.get("timeCreated"))
        # The fingerprint of the stored bytes: their MD5, as S3's ETag is (so
        # the same bytes written twice are not an overwrite, RN-1); a new
        # generation's when Google has no MD5 (a composed object, never ours).
        md5 = found.get("md5Hash")
        fingerprint = md5 if isinstance(md5, str) and md5 else f"g{found.get('generation')}"
        return RemoteObject(key, int(str(found.get("size") or 0)),
                            modified or datetime.fromtimestamp(0, UTC), fingerprint,
                            parse_time(found.get("retentionExpirationTime")))  # fmt: skip

    def check_access(self) -> None:
        """The bucket answers this machine's account, and NOT anyone without
        credentials; with a lock required, its retention policy and this
        account's rights are what they must be."""
        try:
            with _google():
                next(iter(self._client.list_objects(self._bucket, prefix=self._prefix + "/",
                                                    max_results=1, first_page_only=True)), None)  # fmt: skip
        except ObjectMissing:
            raise DestinationError("provider:NoSuchBucket") from None
        with _google():
            public = self._client.anonymous_can(self._bucket)
        if public:
            raise DestinationError("bucket_is_public")
        if self._lock_min_days is not None:
            self.lock = self._checked_retention(self._lock_min_days)
            self._check_rights(self.lock)

    def lock_rule(self) -> LockRule | None:
        """The bucket's retention policy as a lock: its period in whole days,
        and LOCKED when nobody can shorten or remove it, UNLOCKED when it can
        be, UNKNOWN when this account may not read the bucket's settings. Then
        an object Google keeps says the same thing from below: its
        `retentionExpirationTime` less its `timeCreated` is the period."""
        try:
            with _google():
                bucket = self._client.get_bucket(self._bucket, fields="retentionPolicy")
        except DestinationError as exc:
            if exc.reason != "provider:forbidden":
                raise
            return self._retention_from_an_object()
        policy = bucket.get("retentionPolicy")
        if not isinstance(policy, dict):
            return None
        seconds = int(str(policy.get("retentionPeriod") or 0))
        if seconds <= 0:
            return None
        return LockRule(
            "LOCKED" if policy.get("isLocked") is True else "UNLOCKED", seconds // 86400
        )

    def _retention_from_an_object(self) -> LockRule | None:
        with _google():
            sample = next(iter(self._client.list_objects(self._bucket, prefix=self._prefix + "/",
                                                         max_results=1, first_page_only=True)), None)  # fmt: skip
            if sample is None:
                # Nothing kept yet: keep a few bytes, as the bucket keeps a backup.
                name = self._full(f"checks/retention-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.txt")
                sample = self._client.insert(self._bucket, name, b"MarkX retention check (D-111)\n",
                                             content_type="text/plain", cache_control="no-store",
                                             if_generation_match=0)  # fmt: skip
        created = parse_time(sample.get("timeCreated"))
        until = parse_time(sample.get("retentionExpirationTime"))
        if created is None or until is None:
            return None
        return LockRule("UNKNOWN", int((until - created).total_seconds()) // 86400)

    def _checked_retention(self, min_days: int) -> LockRule:
        """Refuse a bucket whose backups anyone could delete (BK-1), or keep
        for less than `min_days`. PROVISIONAL (D-096, D-111): requiring it and
        the minimum period are for the founder to confirm with F-16."""
        rule = self.lock_rule()
        if rule is None:
            raise DestinationError("retention_policy_missing")
        if rule.days < min_days:
            raise DestinationError(f"retention_policy_too_short:{rule.days}<{min_days}")
        return rule

    def _check_rights(self, rule: LockRule) -> None:
        """What Google says this machine's account may do with the bucket: add,
        read and list, and never delete; while the policy may be unlocked, not
        change the bucket or its access either (either could lift it)."""
        asked = [*_NEEDED_RIGHTS, _DELETE_RIGHT, *_LIFT_RIGHTS]
        with _google():
            held = self._client.test_permissions(self._bucket, asked)
        if _DELETE_RIGHT in held:
            raise DestinationError("server_can_delete_backups")
        if rule.mode != "LOCKED" and held.intersection(_LIFT_RIGHTS):
            raise DestinationError("server_can_lift_the_retention")
        missing = [right.rsplit(".", 1)[-1] for right in _NEEDED_RIGHTS if right not in held]
        if missing:
            raise DestinationError("missing_rights:" + ",".join(missing))

    def anonymous_can_read(self, key: str) -> bool:
        with _google():
            return self._client.anonymous_can(self._bucket, self._full(key))

    def stated_sha256(self, key: str) -> str | None:
        """The SHA-256 written beside the object when it was put there."""
        with _google():
            found = self._client.get_object(self._bucket, self._full(key))
        metadata = found.get("metadata")
        stated = metadata.get(SHA256_METADATA) if isinstance(metadata, dict) else None
        return str(stated) if stated else None

    def put_file(self, key: str, path: Path, sha256: str) -> RemoteObject:
        try:
            with _google():
                made, md5 = self._client.upload_file(
                    self._bucket, self._full(key), path,
                    content_type="application/octet-stream", cache_control="no-store",
                    metadata={SHA256_METADATA: sha256}, if_generation_match=0,
                    chunk_bytes=self._chunk,
                )  # fmt: skip
        except DestinationError as exc:
            if exc.reason == "provider:conditionNotMet":
                # Something is already stored under this name; it is never replaced.
                raise VerificationFailed("object_exists", key) from None
            raise
        size = path.stat().st_size
        if int(str(made.get("size") or -1)) != size:
            raise VerificationFailed("size_mismatch", key)
        if made.get("md5Hash") != md5:
            raise VerificationFailed("readback_mismatch", key)
        # Read back in full, as on S3 (BK-3).
        with self.reader(key) as stream:
            got_sha, got_size = _hash_stream(stream)
        if got_size != size or got_sha != sha256:
            raise VerificationFailed("readback_mismatch", key)
        remote = self._remote(key, made)
        if self.lock is not None and self._lock_min_days is not None:
            needed = datetime.now(UTC) + timedelta(days=self._lock_min_days, minutes=-1)
            if remote.locked_until is None or remote.locked_until < needed:
                # The bucket's policy did not reach this object.
                raise VerificationFailed("object_not_locked", key)
        return remote

    def head(self, key: str) -> RemoteObject | None:
        try:
            with _google():
                found = self._client.get_object(self._bucket, self._full(key))
        except ObjectMissing:
            return None
        return self._remote(key, found)

    @contextmanager
    def reader(self, key: str, version_id: str | None = None) -> Iterator[IO[bytes]]:
        """The object's current bytes, or one older generation's (RN-1)."""
        with _google():
            response = self._client.open_media(self._bucket, self._full(key), generation=version_id)
        try:
            with _google():
                yield cast("IO[bytes]", response)
        finally:
            response.release_conn()

    def read_bytes(self, key: str, *, limit: int, version_id: str | None = None) -> bytes:
        with self.reader(key, version_id) as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise DestinationError("object_too_large")
        return data

    def list(self, prefix: str) -> Iterator[RemoteObject]:
        with _google():
            for found in self._client.list_objects(self._bucket, prefix=f"{self._prefix}/{prefix}"):
                yield self._remote(str(found["name"])[len(self._prefix) + 1 :], found)

    def delete(self, key: str) -> None:
        with _google():
            self._client.delete(self._bucket, self._full(key))

    def list_versions(self, prefix: str) -> Iterator[ObjectVersion]:
        """Every stored generation under `prefix` (a bucket without versioning
        keeps one per object). Google has no delete markers."""
        with _google():
            for found in self._client.list_objects(self._bucket, prefix=f"{self._prefix}/{prefix}",
                                                   versions=True):  # fmt: skip
                remote = self._remote(str(found["name"])[len(self._prefix) + 1 :], found)
                yield ObjectVersion(remote.key, str(found.get("generation")), remote.last_modified,
                                    "timeDeleted" not in found, False, remote.size, remote.etag)  # fmt: skip

    def versions(self, key: str) -> Sequence[ObjectVersion]:
        found = [v for v in self.list_versions(key) if v.key == key]
        return sorted(found, key=lambda v: (v.is_latest, v.last_modified), reverse=True)

    def purge(self, key: str) -> bool:
        """Remove every generation of one object (retention only, run away
        from the server). False when the bucket's retention still keeps one:
        it stays, and a later run removes it once the period has passed."""
        held = False
        for version in [v for v in self.list_versions(key) if v.key == key]:
            try:
                with _google():
                    self._client.delete(
                        self._bucket, self._full(key), generation=version.version_id
                    )
            except DestinationError as exc:
                if exc.reason == "provider:retentionPolicyNotMet":
                    held = True
                    continue
                if isinstance(exc, ObjectMissing):
                    continue
                raise
        return not held

    def extend_lock(self, key: str, until: datetime) -> datetime | None:
        """Google cannot lengthen one object's retention: the date it already
        has, unchanged (the runner does not ask, `extends_locks` is False)."""
        head = self.head(key)
        return head.locked_until if head else None

    def abort_stale_uploads(self, older_than: timedelta) -> int:
        """An unfinished resumable upload is never an object, and Google ends
        its session by itself after a week: nothing to abort."""
        return 0

    def close(self) -> None:
        self._client.close()


def make_destination(config: object) -> Destination:
    """The destination a `BackupConfig` names."""
    from markx.backup.config import BackupConfig

    assert isinstance(config, BackupConfig)
    if config.destination == "local":
        return LocalDestination(config.destination_dir, prefix=config.destination_prefix)
    if config.destination == "gcs":
        assert config.destination_bucket is not None
        return GCSDestination(
            GCSClient(config.gcs_settings(config.destination_endpoint_url)),
            config.destination_bucket,
            prefix=config.destination_prefix,
            offsite=config.offsite,
            identity=config.destination_identity,
            lock_min_days=config.object_lock_min_days if config.object_lock_required else None,
        )
    return S3Destination(
        config.destination_settings(),
        prefix=config.destination_prefix,
        offsite=config.offsite,
        identity=config.destination_identity,
        lock_min_days=config.object_lock_min_days if config.object_lock_required else None,
    )
