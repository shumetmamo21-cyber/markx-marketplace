"""The backup set's manifest (D-094): what the set holds, signed.

The manifest is written last; its presence, a valid signature from a
trusted signer and `status == "complete"` are what make a set a recovery
point. It is not encrypted, because retention and the weekly check read it
without the recovery key, so it holds nothing that says how large the business
is (BK-15, D-138): no row or file is counted, no table is named. What counts is in
`details.mxb`, encrypted like the file list `files.index.mxb`, and named here by
its hash; `merge` puts it back once it was opened. A set made before D-138 has
everything in its manifest and no such piece. What remains here: hashes, times, the
release, key ids and the destination's identity.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Any

from markx.backup.crypto import (
    FORMAT_NAME,
    SignatureError,
    SignerKey,
    SigningKey,
    sign_document,
    verify_document,
)

MANIFEST_FORMAT = "markx-backup-set/2"
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
BACKUP_ID = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{8}$")

STATUS_COMPLETE = "complete"
STATUS_INCOMPLETE = "incomplete"  # written, signed, but must not be restored by default


def set_prefix(backup_id: str) -> str:
    if not BACKUP_ID.fullmatch(backup_id):
        raise ValueError("not a backup id")
    return f"sets/{backup_id}"


def manifest_key(backup_id: str) -> str:
    return f"{set_prefix(backup_id)}/manifest.json"


def blob_key(blob_id: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{64}", blob_id):
        raise ValueError("not a blob id")
    return f"objects/{blob_id[:2]}/{blob_id}"


# What the manifest does not say in the open (BK-15).
_COUNTED = {
    "database": ("tables", "rows", "row_counts", "plaintext_bytes", "ciphertext_bytes"),
    "files": (
        "blob_count", "object_count", "total_bytes", "stores", "referenced", "missing_references",
        "missing_by_kind", "unclassified_references", "new_blobs", "reused_blobs",
        "verified_blobs", "skipped",
    ),
}  # fmt: skip


def split(body: dict[str, Any], *, salt: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """The manifest as it is written, and the part of it that is encrypted. The
    salt keeps the hash of a few small numbers from being guessed."""
    open_part, details = dict(body), {"backup_id": body["backup_id"], "salt": salt}
    for section, names in _COUNTED.items():
        open_part[section] = {k: v for k, v in body[section].items() if k not in names}
        details[section] = {k: body[section][k] for k in names if k in body[section]}
    return open_part, details


def merge(manifest: dict[str, Any], details: bytes) -> dict[str, Any]:
    """The whole manifest again. `details` is what `details.mxb` holds: refused
    unless it is exactly what the signed manifest names."""
    named = manifest["details"]
    if hashlib.sha256(details).hexdigest() != named["plaintext_sha256"]:
        raise ManifestRefused("details_do_not_match")
    found = json.loads(details)
    if found.get("backup_id") != manifest["backup_id"]:
        raise ManifestRefused("details_belong_to_another_set")
    return {
        **manifest,
        **{section: {**manifest[section], **found[section]} for section in _COUNTED},
    }


def new_backup_id(now: datetime, token: str) -> str:
    return f"{now.astimezone(UTC).strftime('%Y%m%dT%H%M%SZ')}-{token}"


def encode(manifest: dict[str, Any], signing: SigningKey) -> bytes:
    signed = sign_document({"format": MANIFEST_FORMAT, **manifest}, signing)
    return json.dumps(signed, sort_keys=True, indent=2).encode("utf-8")


class ManifestRefused(Exception):
    """The manifest cannot be trusted or does not describe a restorable set."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def decode(data: bytes, signers: list[SignerKey], *, backup_id: str) -> dict[str, Any]:
    """The verified manifest of `backup_id`. Refuses anything unsigned, signed
    by an untrusted key, altered, of another format, or of another set."""
    if len(data) > MAX_MANIFEST_BYTES:
        raise ManifestRefused("manifest_too_large")
    try:
        document = json.loads(data)
    except (ValueError, UnicodeDecodeError):
        raise ManifestRefused("manifest_not_json") from None
    if not isinstance(document, dict):
        raise ManifestRefused("manifest_not_json")
    try:
        body = verify_document(document, signers)
    except SignatureError as exc:
        raise ManifestRefused(f"signature:{exc}") from None
    if body.get("format") != MANIFEST_FORMAT:
        raise ManifestRefused("unknown_manifest_format")
    if body.get("backup_id") != backup_id:
        # A valid manifest copied under another set's name.
        raise ManifestRefused("manifest_belongs_to_another_set")
    if body.get("encryption", {}).get("format") != FORMAT_NAME:
        raise ManifestRefused("unknown_encryption_format")
    return body
